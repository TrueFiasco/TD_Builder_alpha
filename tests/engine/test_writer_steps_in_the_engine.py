"""The steps the builder's parameter writer applies live in the engine (ticket 104).

A check of a design's menu values (tickets 106 and 107) must judge a value if and only if
the builder writes it as a menu value. That holds only when both run the same code, so the
code moved out of the builder, as it is:

  ``core/param_values.py``   how one value is read (``value_and_expr``, ``is_expression``)
  ``core/param_names.py``    the name a parameter is written under (``resolve_param_name``,
                             its alias table, the sibling rule), and the names a build
                             takes out of a DAT's or a list operator's parameters
  ``core/menu_values.py``    ``entries``: one parameter after the other through the writer's
                             steps, and ``menu_step``: the ones that reach the menu step
  ``core/design_parts.py``   ``writer_params``: the dictionary the writer gets for a node

Nothing a build writes changes; the proof of that is the corpus comparison in the pull
request. The tests here pin each moved function to the writer's result on the commit the
move started from (``34c32f27``), and the builder to the moved functions.

The last tests build every design of ``scripts/design_corpus`` that is in the repository.
Set ``TD_DESIGN_CORPUS`` to a corpus file (``collect.py``) to run them over that too.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (_REPO_ROOT, _REPO_ROOT / "scripts" / "design_corpus"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import design_parts, menu_index, menu_values, param_names, param_values  # noqa: E402
from core import custom_pars  # noqa: E402
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

kb = pytest.mark.requires_kb
_EXECUTION = _REPO_ROOT / "MCP" / "server_core" / "meta_agentic" / "execution"

# The few operators the tests without the KB name, as KB/operators.json lists them.
_FAKE_KB = {"operators": [
    {"name": "Noise TOP", "build_token": "TOP:noise", "parameters": [
        {"code": c, "display_name": d} for c, d in (
            ("type", "Type"), ("period", "Period"), ("amp", "Amplitude"),
            ("harmon", "Harmonics"), ("seed", "Seed"), ("mono", "Monochrome"),
            ("resolutionw", "Resolution"), ("resolutionh", "Resolution"))]},
    {"name": "Container COMP", "build_token": "COMP:container", "parameters": [
        {"code": "align", "display_name": "Align"}, {"code": "w", "display_name": "Width"}]},
    {"name": "LFO CHOP", "build_token": "CHOP:lfo", "parameters": [
        {"code": "wavetype", "display_name": "Type"},
        {"code": "frequency", "display_name": "Frequency"}]},
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step reads ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)


# ---------------------------------------------------------------------------------------
# core/param_values.py
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("given, read", [
    (7, (7, None, True)),
    ("Sine", ("Sine", None, True)),
    (True, (True, None, True)),
    ([1, 2], ([1, 2], None, True)),
    ({"value": "Sine"}, ("Sine", None, True)),
    ({"value": "Sine", "mode": "constant"}, ("Sine", None, False)),
    ({"value": 7, "mode": "constant", "language": "python"}, (7, None, False)),
    ({"expr": "me.digits"}, (0, "me.digits", False)),
    ({"expression": "me.digits", "value": 3}, (3, "me.digits", False)),
    ({"value": "me.digits", "mode": "expression"}, (0, "me.digits", False)),
    ({"value": 0, "expression": "me.digits", "mode": "expression"}, (0, "me.digits", False)),
    ({"value": [1, {"expr": "me.digits"}]}, ([1, {"expr": "me.digits"}], None, True)),
    # "expression" beside a value that is no text: the value, as a constant
    ({"mode": "expression", "value": 3}, (3, None, True)),
])
def test_a_value_is_read_as_the_writer_reads_it(given, read):
    assert param_values.value_and_expr("n1", "period", given) == read


@pytest.mark.parametrize("bad", [{"x": 1, "y": 2}, {}, {"value": {"a": 1}}, {"value": None},
                                 {"mode": "expression"}, {"expr": "", "value": None}, None])
def test_what_is_no_value_fails_with_the_builders_sentence(bad):
    """``None`` too (ticket 207): it says what ``{"value": None}`` says."""
    with pytest.raises(ValueError) as said:
        param_values.value_and_expr("n1", "period", bad)
    assert str(said.value) == (
        f"'n1': parameter 'period' is {'null' if bad is None else str(bad)[:80]}. "
        f"Write the value itself, or "
        f"{{\"expr\": \"absTime.seconds\"}} for an expression; give each component of a "
        f"vector its own parameter or write a list.")


@pytest.mark.parametrize("text, names, promoted", [
    ("me.digits", (), True), ("op('null1')['chan1']", (), True),
    ("absTime.seconds * 2", (), True), ("parent().par.Speed", (), True),
    ("1 + chop ('x')", (), True),
    ("theme.tox", (), False), ("C:/components/text.tox", (), False),
    ("C:\\comps\\me.tox", (), False), ("hold", (), False), ("", (), False),
    ("me.tox", ("externaltox",), False), ("me.tox", ("File", "ExternalTox"), False),
    ("me.tox", ("file",), True),
])
def test_text_the_writer_takes_for_an_expression(text, names, promoted):
    assert param_values.is_expression(text, *names) is promoted


def test_the_builder_reads_a_value_with_the_engines_functions():
    values = tb._VALUES
    assert values.__name__.rpartition(".")[2] == "param_values"
    assert tb.ToeBuilderBridge._value_and_expr is values.value_and_expr
    assert tb._is_expression is values.is_expression
    source = (_EXECUTION / "toe_builder_bridge.py").read_text(encoding="utf-8")
    assert "def _value_and_expr" not in source and "def _is_expression" not in source


# ---------------------------------------------------------------------------------------
# core/param_names.py
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("op_type, family, given, written", [
    ("lfo", "CHOP", "freq", "frequency"), ("lfo", "CHOP", "Type", "wavetype"),
    ("LFO", "chop", " FREQ ", "frequency"), ("composite", "TOP", "Operation", "operand"),
    ("level", "TOP", "brightness", "brightness1"),
    # "scale" was here: it stands for sx and sy, and one value sets both (ticket 261;
    # test_words_for_a_parameter.py holds it)
    ("transform", "TOP", "scalex", "sx"),
])
def test_an_alias_gives_the_parameters_own_name(op_type, family, given, written):
    assert param_names.resolve_param_name(op_type, family, given) == written


@pytest.mark.parametrize("given, written", [
    ("Monochrome", "mono"), ("monochrome", "mono"), ("MONO", "mono"), ("period", "period"),
    ("amplitude", "amp"),                       # the alias table, before the KB
    ("Resolution", "Resolution"),               # the label of two: neither is guessed (ticket 273)
    ("No Such Label", "No Such Label"), ("nosuch", "nosuch"),
])
def test_a_display_name_gives_the_parameters_own_name(fake_kb, given, written):
    assert param_names.resolve_param_name("noise", "TOP", given) == written
    assert param_names.resolve_param_name("noiseTOP", "TOP", given) == written


@kb
@pytest.mark.parametrize("op_type, family, given, written", [
    ("noise", "TOP", "Monochrome", "mono"), ("blur", "TOP", "FilterSize", "size"),
    ("null", "CHOP", "CookType", "cooktype"), ("level", "TOP", "Brightness1", "brightness1"),
    ("noise", "TOP", "Period", "period"), ("rename", "CHOP", "renamefrom", "renamefrom"),
    # a label as the dialog shows it, spaces and all (ticket 273)
    ("blur", "TOP", "Filter Size", "size"), ("null", "CHOP", "Cook Type", "cooktype"),
    ("group", "POP", "group", "group"),
])
def test_a_name_of_the_real_kb_resolves(op_type, family, given, written):
    assert param_names.resolve_param_name(op_type, family, given) == written
    assert resolver.resolve_param_name(op_type, family, given) == written


def test_the_sibling_rule_keeps_a_name_that_would_land_on_another_one_given(fake_kb):
    """``type`` is LFO CHOP's alias of ``wavetype``. A design that gives both would write
    the line ``wavetype`` twice; the name it gave is kept here, and the writer leaves the
    value out (ticket 261: TouchDesigner has no ``type`` there)."""
    assert param_names.written_name("lfo", "CHOP:lfo", "type", {"type"}) == "wavetype"
    assert param_names.written_name("lfo", "CHOP:lfo", "type", {"type", "wavetype"}) == "type"
    assert param_names.written_name("lfo", "CHOP:lfo", "Type", {"type", "wavetype"}) == "Type"
    # the parameter's own name in another case is no sibling of itself: its case is put right
    assert param_names.written_name("lfo", "CHOP:lfo", "WaveType", {"wavetype"}) == "wavetype"
    # the design's type may carry the family; the name step is asked without it
    assert param_names.written_name("CHOP:lfo", "CHOP:lfo", "freq", {"freq"}) == "frequency"
    # a token without a family has none to look the operator up by
    assert param_names.written_name("lfo", "lfo", "freq", {"freq"}) == "freq"


def test_the_name_step_can_be_stood_in_for():
    """The builder hands its own ``resolve_param_name`` over, so a test of a build that
    replaces it still decides the name."""
    assert param_names.written_name("lfo", "CHOP:lfo", "freq", {"freq"},
                                    lambda t, f, p: f"{t}.{f}.{p}") == "lfo.CHOP.freq"


def test_the_resolver_keeps_its_public_names():
    for name in ("resolve_param_name", "get_all_aliases", "USER_FRIENDLY_ALIASES",
                 "kb_lists_parameter", "KB_PATH", "validate_known_issues"):
        assert hasattr(resolver, name), name
    assert resolver.USER_FRIENDLY_ALIASES is param_names.USER_FRIENDLY_ALIASES
    assert resolver.resolve_param_name("lfo", "CHOP", "freq") == "frequency"
    assert resolver.validate_known_issues.__module__ == resolver.__name__
    source = (_EXECUTION / "param_name_resolver.py").read_text(encoding="utf-8")
    assert "USER_FRIENDLY_ALIASES = {" not in source       # one alias table, the engine's


def test_the_value_maps_are_gone():
    """Ticket 104 left the menu step itself (``resolve_menu_value`` and the two value maps)
    for ticket 107, which takes all three away: the menu step writes what the rule says
    (core/menu_rule.py), from the lists of the KB. No file under ``MCP/`` names them."""
    for module in (resolver, tb, param_names, menu_values):
        assert not hasattr(module, "MENU_VALUE_MAP"), module.__name__
        assert not hasattr(module, "resolve_menu_value"), module.__name__
    named = [path.relative_to(_REPO_ROOT).as_posix()
             for path in sorted((_REPO_ROOT / "MCP").rglob("*.py"))
             if "MENU_VALUE_MAP" in (text := path.read_text(encoding="utf-8", errors="replace"))
             or "resolve_menu_value" in text]
    assert named == []


@kb
def test_the_kb_is_parsed_once_for_the_name_step_and_the_resolver():
    assert resolver._load_kb() is param_names.load_kb()
    assert param_names.load_kb(resolver.KB_PATH) is param_names.load_kb()


def test_the_aliases_of_an_operator(fake_kb):
    assert resolver.get_all_aliases("noise", "TOP") == {
        "type": "type", "period": "period", "amp": "amp", "harmon": "harmon", "seed": "seed",
        "mono": "mono", "resolutionw": "resolutionw", "resolutionh": "resolutionh",
        "amplitude": "amp", "harmonics": "harmon", "monochrome": "mono",
        "roughness": "rough", "exponent": "exp"}       # "resolution" is the label of two


@pytest.mark.parametrize("params, op_file, taken, left", [
    ({"File": "a.txt", "syncfile": True, "x": 1}, None,
     {"file": "a.txt", "syncfile": True}, {"x": 1}),
    ({"x": 1, "loadonstart": 0}, "b.txt", {"loadonstart": 0}, {"x": 1}),
    # nothing names a file as text: the parameters stay, lower-case and at the end
    ({"File": {"expr": "me.digits"}, "x": 1}, None, None,
     {"x": 1, "file": {"expr": "me.digits"}}),
    ({"SyncFile": True, "x": 1}, None, None, {"x": 1, "syncfile": True}),
    ({"x": 1}, 5, None, {"x": 1}),
    ({"x": 1}, None, None, {"x": 1}),
])
def test_a_dats_file_link_is_taken_out_of_its_parameters(params, op_file, taken, left):
    assert param_names.take_file_link(params, op_file, "DAT:text") == taken
    assert list(params.items()) == list(left.items())


def test_the_builder_takes_a_file_link_with_the_engines_rule():
    source = (_EXECUTION / "toe_builder_bridge.py").read_text(encoding="utf-8")
    assert "_NAMES.take_file_link(" in source and "_NAMES.item_list_names(" in source
    assert "_DAT_FILE_LINK_PARAMS" not in source


def test_a_list_field_given_by_its_label_gets_its_own_name():
    by_label = lambda t, f, p: {"Position": "pt0pos", "Weight": "pt0weight"}.get(p, p)  # noqa: E731
    params = {"Position": [1, 2, 3], "numpts": 2, "pt1posx": 4}
    assert param_names.item_list_names("POP:line", params, by_label) == (
        {"pt0pos": [1, 2, 3], "numpts": 2, "pt1posx": 4}, None)
    assert list(param_names.item_list_names("POP:line", params, by_label)[0]) == [
        "pt0pos", "numpts", "pt1posx"]
    # a label and its own name both given: the build stops on it
    both = {"Position": [1, 2, 3], "pt0pos": [4, 5, 6]}
    assert param_names.item_list_names("POP:line", both, by_label) == (
        both, ("Position", "pt0pos"))
    # an operator with no list, and a name that is no label, are left alone
    assert param_names.item_list_names("TOP:noise", params, by_label) == (params, None)
    assert param_names.item_list_names("POP:line", {"numpts": 2}, None) == ({"numpts": 2}, None)


# ---------------------------------------------------------------------------------------
# core/menu_values.py: one parameter after the other through the writer's steps
# ---------------------------------------------------------------------------------------

def _entries(params, td_type, op_type, **more):
    return [(e.kind, e.given, e.written, e.value, e.expression)
            for e in menu_values.entries(params, td_type, op_type, "n1", **more)]


def test_an_alias_reaches_the_menu_step_under_the_name_written():
    assert _entries({"freq": 2, "type": "Sine"}, "CHOP:lfo", "lfo") == [
        (menu_values.STEP, "freq", "frequency", 2, None),
        (menu_values.STEP, "type", "wavetype", "Sine", None)]


def test_the_sibling_rule_is_applied_before_the_menu_step(fake_kb):
    assert _entries({"type": "Sine", "wavetype": "ramp"}, "CHOP:lfo", "lfo") == [
        (menu_values.NO_PLACE, "type", "type", "Sine", None),       # left out (ticket 261)
        (menu_values.STEP, "wavetype", "wavetype", "ramp", None)]


def test_a_constant_object_an_expression_and_a_display_name(fake_kb):
    params = {"type": {"value": "Sparse"}, "period": {"value": 7, "mode": "constant"},
              "amp": {"expr": "absTime.seconds"}, "harmon": "me.digits",
              "seed": {"value": "me.digits", "mode": "constant"}, "Monochrome": True,
              "Amplitude": {"expression": "me.digits", "value": "big"}}
    assert _entries(params, "TOP:noise", "noise") == [
        (menu_values.STEP, "type", "type", "Sparse", None),
        (menu_values.STEP, "period", "period", 7, None),
        (menu_values.STEP, "amp", "amp", 0, "absTime.seconds"),
        (menu_values.STEP, "harmon", "harmon", 0, "me.digits"),       # promoted
        (menu_values.STEP, "seed", "seed", "me.digits", None),        # a constant, as said
        (menu_values.STEP, "Monochrome", "mono", True, None),
        # the alias lands on ``amp``, which the design gives too: left out (ticket 261)
        (menu_values.NO_PLACE, "Amplitude", "Amplitude", "big", "me.digits")]


def test_the_list_forms_leave_before_the_menu_step(fake_kb):
    params = {"resolution": [1280, 720], "t": [1, {"expr": "me.digits"}, 3],
              "fromrange": [0, 1], "period": [1, 2], "Translate": {"value": [4, 5]},
              "t ": [1, 2], "size": [9], "RESOLUTION": (1, 2)}
    got = list(menu_values.entries(params, "TOP:noise", "noise", "n1"))
    assert [(e.kind, e.given, e.value, e.names) for e in got] == [
        (menu_values.RESOLUTION, "resolution", [1280, 720], ("resolutionw", "resolutionh")),
        (menu_values.VECTOR, "t", [1, {"expr": "me.digits"}, 3], ("tx", "ty", "tz")),
        (menu_values.INDEXED, "fromrange", [0, 1], ("fromrange",)),
        (menu_values.STEP, "period", [1, 2], ()),      # no list form: written as text
        (menu_values.VECTOR, "Translate", [4, 5], ("tx", "ty", "tz")),
        (menu_values.NO_LABEL, "t ", [1, 2], ()),      # the name is compared as given
        (menu_values.STEP, "size", [9], ()),           # one value is no vector
        (menu_values.RESOLUTION, "RESOLUTION", (1, 2), ("resolutionw", "resolutionh"))]
    assert [e.written for e in got if e.kind == menu_values.STEP] == ["period", "size"]


def test_a_name_with_a_space_is_left_out_before_the_menu_step(fake_kb):
    assert _entries({"No Such Label": 3, "mono": True}, "TOP:noise", "noise") == [
        (menu_values.NO_LABEL, "No Such Label", "No Such Label", 3, None),
        (menu_values.STEP, "mono", "mono", True, None)]


def test_a_file_path_is_never_taken_for_an_expression(fake_kb):
    assert _entries({"externaltox": "me.tox", "file": "ext.assets/x.tox"},
                    "COMP:container", "container") == [
        (menu_values.STEP, "externaltox", "externaltox", "me.tox", None),
        (menu_values.STEP, "file", "file", 0, "ext.assets/x.tox")]


def test_a_value_no_build_reads_raises_for_the_writer_and_is_passed_over_for_a_reader(fake_kb):
    params = {"type": "sparse", "period": {"x": 1}, "amp": 2, 7: 1}
    with pytest.raises(ValueError, match="'n1': parameter 'period' is"):
        list(menu_values.entries(params, "TOP:noise", "noise", "n1"))
    assert _entries(params, "TOP:noise", "noise", strict=False) == [
        (menu_values.STEP, "type", "type", "sparse", None),
        (menu_values.STEP, "amp", "amp", 2, None)]


def test_the_name_step_handed_in_decides_the_name():
    assert _entries({"Operation": "times"}, "TOP:comp", "composite",
                    resolve=lambda t, f, p: "operand" if p == "Operation" else p) == [
        (menu_values.STEP, "Operation", "operand", "times", None)]


def _lines(params, td_type, op_type):
    """The writer alone, on a builder that settled no design: no value was judged, so
    every value is written as given (ticket 107; what a build writes for a value the rule
    repairs is in test_menu_values_judged.py)."""
    b = ToxBuilder("no_such_folder", verbose=False)
    return (b._param_lines(params, td_type, op_type, "p/n1", "p", "n1"),
            list(b.build_warnings), list(b._adjusted))


# Ticket 261: no line for a word beside the parameter's own name. TouchDesigner has no
# parameter of that name and dropped the line without a word.
_BESIDE = ("'n1': \"{0}\" is another word for {1}, which the design gives too, so {2} was left "
           "out: {1} counts.")
_LEFT_OUT = ("'n1': no parameter with the label '{}' was found, so it was left out. Use the "
             "parameter's own name (get_operator_info lists them).")


@kb
@pytest.mark.parametrize("params, td_type, op_type, lines, warnings, adjusted", [
    ({"freq": 2, "type": "Sine"}, "CHOP:lfo", "lfo",
     ["frequency 0 2", "wavetype 0 Sine"], [],
     ["n1: freq written as frequency", "n1: type written as wavetype"]),
    ({"Operation": "mult"}, "TOP:comp", "composite", ["operand 0 mult"], [],
     ["n1: Operation written as operand"]),
    ({"Monochrome": True}, "TOP:noise", "noise", ["mono 0 on"], [],
     ["n1: Monochrome written as mono"]),
    ({"Monochrome": True, "mono": False}, "TOP:noise", "noise",
     ["mono 0 off"], [_BESIDE.format("Monochrome", "mono", "true")], []),
    ({"type": "Sine", "wavetype": "ramp"}, "CHOP:lfo", "lfo",
     ["wavetype 0 ramp"], [_BESIDE.format("type", "wavetype", '"Sine"')], []),
    # Ticket 248: ``group`` is the number of blocks of the Group POP's input groups, and a
    # text is no number of blocks, so it is left out, and said.
    ({"group": "a", "grname": "b"}, "POP:group", "group", ["grname 0 b"],
     ["'n1': \"group\" is the number of blocks of a sequence (Group), and \"a\" is no whole "
      "number, so it was left out. Give the field meant its own value: block 0 has "
      "group0combine, group0name and group0invert; block 1 is group1combine and so on."], []),
    ({"type": {"value": "Sparse"}, "period": {"value": 7, "mode": "constant"},
      "amp": {"expr": "absTime.seconds"}, "harmon": "me.digits",
      "seed": {"value": "me.digits", "mode": "constant"}}, "TOP:noise", "noise",
     ["type 0 Sparse", "period 0 7", "amp 49 0 absTime.seconds", "harmon 49 0 me.digits",
      "seed 0 me.digits"], [], []),
    # ticket 254: a parameter of one field gets the first value (the rest is named before
    # the build, by design_parts' left_over)
    ({"resolution": [1280, 720], "t": [1, 2, 3], "fromrange": [0, 1], "period": [1, 2]},
     "TOP:noise", "noise",
     ["resolutionw 0 1280", "resolutionh 0 720", "tx 0 1", "ty 0 2", "tz 0 3",
      "fromrange1 0 0", "fromrange2 0 1", "period 0 1"], [], []),
    ({"No Such Label": 3, "mono": True}, "TOP:noise", "noise", ["mono 0 on"],
     [_LEFT_OUT.format("No Such Label")], []),
    ({"Group Name": "a"}, "POP:group", "group", [], [_LEFT_OUT.format("Group Name")], []),
    ({"externaltox": "me.tox", "file": "ext.assets/x.tox"}, "COMP:base", "base",
     ["externaltox 0 me.tox", "file 49 0 ext.assets/x.tox"], [], []),
    # ``const`` wrote const1, which no operator has (ticket 254): a numbered list of the table
    ({"t": [1, {"expr": "me.digits"}, "op('a')[0]"], "torange": [{"value": 2}, "me.digits"]},
     "TOP:noise", "noise",
     ["tx 0 1", "ty 49 0 me.digits", "tz 49 0 op('a')[0]", "torange1 0 2",
      "torange2 49 0 me.digits"], [], []),
])
def test_the_writer_writes_what_it_wrote_before_the_move(params, td_type, op_type, lines,
                                                         warnings, adjusted):
    assert _lines(params, td_type, op_type) == (lines, warnings, adjusted)


# ---------------------------------------------------------------------------------------
# core/design_parts.py: the dictionary the writer gets
# ---------------------------------------------------------------------------------------

def _settled(*ops, as_tox=False, **design):
    parts = design_parts.settle({"operators": list(ops), **design}, as_tox=as_tox,
                                root="p" if as_tox else "project1")
    assert not parts.problems, parts.problems
    return parts, {n.name: n for n in parts.design.walk()}


def _given(op, **more):
    parts, nodes = _settled(op)
    return design_parts.writer_params(nodes[op["name"]], parts, **more)


_FRAG = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"
_ALIGN = [{"name": "Align", "type": "menu", "menuNames": ["left", "right"],
           "menuLabels": ["Left", "Right"], "default": "left"},
          {"name": "Tint", "type": "rgb"}]


def test_an_operators_parameters_reach_the_writer_as_the_design_gives_them():
    op = {"name": "n1", "type": "noise", "family": "TOP", "params": {"period": 2},
          "parameters": {"type": "sparse"}, "expressions": {"amp": "me.digits", "period": "1+1"}}
    before = copy.deepcopy(op)
    got = _given(op)
    assert list(got.items()) == [
        ("period", {"expr": "1+1", "value": 2}), ("type", "sparse"),
        ("amp", {"expr": "me.digits", "value": 0})]
    assert op == before and _given(op) is not got


def test_an_expression_listed_apart_reaches_the_writer_too():
    parts, nodes = _settled({"name": "n1", "type": "noise", "family": "TOP",
                             "parameters": {"period": 2}},
                            expressions=[{"operator": "n1", "param": "amp", "expression": "1"}])
    assert design_parts.writer_params(nodes["n1"], parts) == {
        "period": 2, "amp": {"expr": "1", "value": 0}}


def test_no_parameter_of_a_palette_node_reaches_the_writer():
    assert _given({"name": "a1", "palette": "audioAnalysis", "parameters": {"Gain": 2}}) == {}
    assert _given({"name": "a1", "palette": "audioAnalysis", "type": "container",
                   "family": "COMP", "parameters": {"align": "left"}}) == {}


def test_parameters_that_are_no_object_give_none():
    """The design is refused with a sentence (ticket 97); a caller that writes all the same
    is handed no parameters."""
    parts = design_parts.settle({"operators": [
        {"name": "n1", "type": "noise", "family": "TOP", "parameters": [1]}]})
    (said,) = parts.problems
    assert said.startswith("'n1': \"parameters\" must be an object of parameter names")
    assert design_parts.writer_params(parts.design.top[0], parts) == {}


def test_subcompname_of_an_external_component_is_taken_out():
    op = {"name": "c1", "external_tox": "comps/x.tox",
          "parameters": {"opviewer": "a", "SubCompName": "inner", "subcompname": "second"}}
    assert _given(op) == {"opviewer": "a", "subcompname": "second"}    # the first one only
    # on any other node it is a parameter like the rest
    assert _given({"name": "c1", "type": "base", "family": "COMP",
                   "parameters": {"subcompname": "inner"}}) == {"subcompname": "inner"}


def test_the_file_link_of_a_dat_is_taken_out():
    dat = {"name": "d1", "type": "text", "family": "DAT"}
    assert _given(dict(dat, parameters={"file": "a.txt", "syncfile": True, "language": "glsl"})) \
        == {"language": "glsl"}
    assert _given(dict(dat, file="a.txt", parameters={"LoadOnStart": 1, "language": "glsl"})) \
        == {"language": "glsl"}
    # no file named as text: the three stay, as the builder leaves them
    kept = _given(dict(dat, parameters={"File": {"expr": "me.digits"}, "language": "glsl"}))
    assert list(kept.items()) == [("language", "glsl"), ("file", {"expr": "me.digits"})]
    # and on an operator that is no DAT ``file`` is a parameter like the rest
    assert _given({"name": "m1", "type": "moviefilein", "family": "TOP",
                   "parameters": {"file": "a.mov"}}) == {"file": "a.mov"}


def test_a_components_own_custom_values_are_taken_out():
    """The specification's first example: a Container COMP with its own menu ``Align``.
    The build writes ``Align`` as a custom value; read as the built-in ``align`` (words
    ``none``, ``horizlr`` ...) the value ``left`` would be refused."""
    comp = {"name": "c1", "type": "container", "family": "COMP", "customPars": _ALIGN,
            "parameters": {"Align": "left", "w": 300, "Tintr": 0.5, "Tint": [1, 0, 0]}}
    assert _given(comp) == {"w": 300}
    assert _given(dict(comp, operators=[{"name": "n1", "type": "null", "family": "TOP"}])) \
        == {"w": 300}
    # custom parameters have no effect on an operator that is no component: their values are
    # left out too, as the warning says (ticket 258: written, they are lines for a parameter
    # that is not there)
    top = {"name": "n1", "type": "noise", "family": "TOP", "customPars": _ALIGN,
           "parameters": {"Align": "left", "period": 2}}
    assert _given(top) == {"period": 2}
    # a declaration or a value the build refuses: the parameters as they are
    bad = dict(comp, parameters={"Align": "nowhere", "w": 300})
    parts = design_parts.settle({"operators": [bad]})
    assert design_parts.writer_params(parts.design.node_of(bad), parts) == bad["parameters"]


def test_the_items_of_a_list_operator_are_taken_out():
    line = {"name": "l1", "type": "line", "family": "POP",
            "parameters": {"pt0pos": [1, 2, 3], "pt1posx": 4, "numpts": 2, "pt": 3}}
    assert _given(line) == {"numpts": 2}
    mix = {"name": "m1", "type": "layermix", "family": "TOP",
           "parameters": {"lay0opacity": 0.5, "resmult": True}}
    assert _given(mix) == {"resmult": True}
    # the same names on an operator that has no list are parameters like the rest
    assert _given({"name": "n1", "type": "noise", "family": "TOP",
                   "parameters": {"pt0posx": 4}}) == {"pt0posx": 4}


def test_the_links_of_a_glsl_top_with_uniforms_are_taken_out():
    glsl = {"name": "g1", "type": "glsl", "family": "TOP", "uniforms": {"uScale": 1.5},
            "parameters": {"pixeldat": "my_pixel", "shader_dat": "other", "computedat": "",
                           "outputresolution": "custom", "resolution": [64, 64]}}
    assert _given(glsl) == {"outputresolution": "custom", "resolution": [64, 64]}
    # the build says which links it pointed at a helper DAT; a link it did not point stays
    assert _given(glsl, linked=()) == {"computedat": "", "outputresolution": "custom",
                                       "resolution": [64, 64]}
    assert _given(glsl, linked=["computedat"]) == _given(glsl)
    # a link the design sets to the name of a DAT is the design's own and is written
    # (and with no pixel shader beside it, its shader is the one that runs: ticket 276)
    named = dict(glsl, parameters={"computedat": "my_compute", "seed": 1})
    assert _given(named) == {"computedat": "my_compute", "seed": 1, "mode": "compute"}
    # the design's own DAT of the helper's name is linked wherever it stands (ticket 160)
    dat = {"name": "g1_compute", "type": "text", "family": "DAT"}
    for both in ((dat, glsl), (glsl, dat)):
        parts, nodes = _settled(*both)
        assert "computedat" not in design_parts.writer_params(nodes["g1"], parts)
    # a node of that name that is no DAT is never linked, wherever it stands: the build
    # docks no helper, and the empty link stays the design's own (ticket 167)
    for other in ({"name": "g1_compute", "type": "null", "family": "TOP"},
                  {"name": "g1_compute", "type": "base", "family": "COMP"},
                  {"name": "g1_compute", "type": "container", "operators": []},
                  {"name": "g1_compute", "palette": "audioAnalysis"}):
        for both in ((other, glsl), (glsl, other)):
            parts, nodes = _settled(*both)
            assert "computedat" in design_parts.writer_params(nodes["g1"], parts), other
    # without uniforms the GLSL TOP is written like any operator: the links the design sets
    # are its own, the empty one is the build's
    plain = {k: v for k, v in glsl.items() if k != "uniforms"}
    assert _given(plain) == {k: v for k, v in glsl["parameters"].items() if k != "computedat"}


def test_an_empty_link_of_any_operator_with_a_helper_is_the_builds_own():
    script = {"name": "s1", "type": "script", "family": "CHOP",
              "parameters": {"callbacks": "", "timeslice": True}}
    assert _given(script) == {"timeslice": True}
    assert _given(script, linked=()) == script["parameters"]
    mine = dict(script, parameters={"callbacks": "mine"})
    assert _given(mine) == {"callbacks": "mine"}
    # an operator with no helper of that kind keeps what the design gave
    noise = {"name": "n1", "type": "noise", "family": "TOP", "parameters": {"callbacks": ""}}
    assert _given(noise) == {"callbacks": ""}


def test_the_two_values_the_builder_sets_itself_are_in_it():
    sopto = {"name": "s1", "type": "sopto", "family": "CHOP", "parameters": {"sop": "box1"}}
    assert list(_given(sopto).items()) == [("sop", "box1"), ("attribscope", "P")]
    assert _given(dict(sopto, parameters={"attribscope": "P N"})) == {"attribscope": "P N"}
    assert _given(dict(sopto, parameters={"attscope": "N"})) == {"attscope": "N"}
    pop = {"name": "g1", "type": "glsl", "family": "POP", "parameters": {"seed": 1}}
    assert list(_given(pop).items()) == [("seed", 1), ("outputattrs", "P")]
    assert _given(dict(pop, parameters={"outputattrs": "P Color"})) == {"outputattrs": "P Color"}
    assert _given({"name": "n1", "type": "noise", "family": "TOP"}) == {}


def test_what_the_build_adds_at_write_time_comes_before_its_own_values():
    """A conversion operator gets its source from its first wire: only a build knows it."""
    sopto = {"name": "s1", "type": "sopto", "family": "CHOP"}
    assert list(_given(sopto, own={"sop": "op('box1')"}).items()) == [
        ("sop", "op('box1')"), ("attribscope", "P")]
    assert list(_given(sopto).items()) == [("attribscope", "P")]


@pytest.mark.parametrize("as_tox", [False, True])
def test_a_parent_of_the_parent_form_is_a_component_like_another(as_tox):
    parent = {"name": "c1", "type": "container", "customPars": _ALIGN,
              "parameters": {"Align": "right", "w": 300}}
    child = {"name": "n1", "type": "noise", "family": "TOP", "parent": "c1",
             "parameters": {"period": 2}}
    parts, nodes = _settled(parent, child, as_tox=as_tox)
    assert nodes["n1"].scope == ("c1",)
    assert design_parts.writer_params(nodes["c1"], parts) == {"w": 300}
    assert design_parts.writer_params(nodes["n1"], parts) == {"period": 2}
    # a parent nobody defines has no parameters
    parts, nodes = _settled(child, as_tox=as_tox)
    assert design_parts.writer_params(nodes["c1"], parts) == {}


# ---------------------------------------------------------------------------------------
# core/menu_values.py: what reaches the menu step for a node
# ---------------------------------------------------------------------------------------

def _steps(op, **more):
    parts, nodes = _settled(op)
    return [tuple(s) for s in menu_values.menu_step(nodes[op["name"]], parts, **more)]


def test_a_custom_menu_of_a_component_never_reaches_the_menu_step(fake_kb):
    comp = {"name": "c1", "type": "container", "family": "COMP", "customPars": _ALIGN,
            "parameters": {"Align": "left", "w": 300}}
    assert _steps(comp) == [("w", "w", 300, None)]
    # without the declaration the name is the built-in parameter's label, and it does
    assert _steps({k: v for k, v in comp.items() if k != "customPars"}) == [
        ("Align", "align", "left", None), ("w", "w", 300, None)]


def test_the_menu_step_of_a_node(fake_kb):
    op = {"name": "n1", "type": "noise", "family": "TOP",
          "parameters": {"type": {"value": "Sparse", "mode": "constant"}, "Monochrome": True,
                         "amp": {"expr": "me.digits", "value": 2}, "harmon": "op('a')[0]",
                         "t": [1, 2, 3], "resolution": [64, 64], "No Such": 1}}
    assert _steps(op) == [
        ("type", "type", "Sparse", None), ("Monochrome", "mono", True, None),
        ("amp", "amp", 2, "me.digits"), ("harmon", "harmon", 0, "op('a')[0]")]
    parts, nodes = _settled(op)
    step = next(menu_values.menu_step(nodes["n1"], parts))
    assert (step.given, step.written, step.value, step.expression) == \
        ("type", "type", "Sparse", None)
    # a value no build reads is a problem of the design (ticket 166), and is passed over
    bad = dict(op, parameters=dict(op["parameters"], period={"x": 1}))
    parts = design_parts.settle({"operators": [bad]})
    said, = parts.problems
    assert said.startswith("'n1': parameter 'period' is {'x': 1}. ")
    assert [tuple(x) for x in menu_values.menu_step(next(iter(parts.design.walk())), parts)] == \
        _steps(op)


def test_a_node_no_parameter_is_written_for_has_no_menu_step(fake_kb):
    assert _steps({"name": "a1", "palette": "audioAnalysis", "parameters": {"Gain": 2}}) == []
    assert _steps({"name": "n1", "type": "noise", "family": "TOP"}) == []
    assert _steps({"name": "n1", "type": 5, "parameters": {"period": 1}}) == []


def test_the_type_the_name_step_is_asked_with_is_the_designs_own():
    parts, nodes = _settled({"name": "o1", "parameters": {"freq": 1}},
                            {"name": "l1", "type": "lfoCHOP", "parameters": {"freq": 1}},
                            {"name": "c1", "operators": [{"name": "x", "type": "null"}],
                             "type": "base", "family": "COMP"},
                            containers=[{"name": "c2"}])
    assert [menu_values.design_type(nodes[n]) for n in ("o1", "l1", "c1", "c2")] == [
        "null", "lfoCHOP", "base", "container"]
    parent = {"name": "p1", "type": "geometry", "family": "COMP", "parameters": {"w": 1}}
    child = {"name": "x", "type": "null", "parent": "p1"}
    parts, nodes = _settled(parent, child, as_tox=True)
    assert menu_values.design_type(nodes["p1"]) == "geometry"
    # Without a type the parent is what any operator is without one, a CHOP:null: it holds
    # nothing, as in the design that lists "x" inside "p1" (ticket 97).
    del parent["type"], parent["family"]
    (said,) = design_parts.settle({"operators": [parent, child]}, as_tox=True, root="p").problems
    assert said.startswith("'p1' is a CHOP:null, not a component")


# ---------------------------------------------------------------------------------------
# The builder: its four calls of the parameter writer take the dictionary from the engine
# ---------------------------------------------------------------------------------------

def _watch(monkeypatch):
    """Every dictionary ``writer_params`` hands out, and every one ``_param_lines`` gets."""
    handed, got = [], []
    real_params, real_lines = design_parts.writer_params, tb.ToeBuilderBridge._param_lines

    def writer_params(node, parts, **more):
        out = real_params(node, parts, **more)
        handed.append((node.path, out, more))
        return out

    def param_lines(self, params, td_type, op_type, full_path, container_path, name):
        got.append((full_path, params))
        return real_lines(self, params, td_type, op_type, full_path, container_path, name)

    monkeypatch.setattr(tb._PARTS, "writer_params", writer_params)
    monkeypatch.setattr(tb.ToeBuilderBridge, "_param_lines", param_lines)
    return handed, got


@kb
@pytest.mark.parametrize("as_tox", [False, True])
def test_the_four_calls_of_the_parameter_writer_take_its_dictionary(tmp_path, monkeypatch,
                                                                    as_tox):
    handed, got = _watch(monkeypatch)
    ops = [
        {"name": "n1", "type": "noise", "family": "TOP", "parameters": {"period": 2}},
        {"name": "g1", "type": "glsl", "family": "TOP", "uniforms": {"uScale": 1.5},
         "pixel_shader": _FRAG, "parameters": {"outputresolution": "custom"}},
        {"name": "c1", "type": "container", "family": "COMP", "customPars": _ALIGN,
         "parameters": {"Align": "right", "w": 300},
         "operators": [{"name": "s1", "type": "sopto", "family": "CHOP"}]},
        {"name": "p1", "type": "base", "family": "COMP", "parameters": {"w": 5}},
        {"name": "k1", "type": "null", "family": "TOP", "parent": "p1"},
    ]
    design = {"operators": ops}
    if as_tox:
        b = ToxBuilder(str(tmp_path), verbose=False)
        b._collapse_tox = lambda n: None
        b.build_tox(design, "p")
    else:
        b = tb.ToeBuilderBridge(tmp_path, verbose=False)
        b._collapse = lambda n: None
        b.build_from_design(design, "p")
    root = "p" if as_tox else "project1"
    wanted = ["n1", "g1", "c1", "c1/s1", "p1", "p1/k1"]
    assert sorted(path for path, _ in got) == sorted(f"{root}/{w}" for w in wanted)
    # The builder's own calls name what it links and sets itself; a check that reads the
    # same dictionary during the build (menu_values.text_findings, ticket 259) names neither.
    handed = [h for h in handed if h[2]]
    assert len(handed) == len(got)
    for path, params in got:
        assert any(params is out and path == at for at, out, _ in handed), path
    assert dict((p, d) for p, d in got)[f"{root}/c1"] == {"w": 300}
    assert dict((p, d) for p, d in got)[f"{root}/c1/s1"] == {"attribscope": "P"}
    glsl = next(more for at, _, more in handed if at == f"{root}/g1")
    assert set(glsl["linked"]) == {"computedat", "pixeldat"}      # what the build linked


@kb
def test_a_conversion_operators_source_is_handed_over_as_the_builds_own(tmp_path, monkeypatch):
    handed, got = _watch(monkeypatch)
    b = ToxBuilder(str(tmp_path), verbose=False)
    b._collapse_tox = lambda n: None
    b.build_tox({"operators": [{"name": "box1", "type": "box", "family": "SOP"},
                               {"name": "s1", "type": "sopto", "family": "CHOP"}],
                 "connections": [{"from": "box1", "to": "s1"}]}, "p")
    # the first asking is the pass over the menu values, which names nothing of the build's
    more = next(more for at, _, more in handed if at == "p/s1" and more)
    assert more["own"] == {"sop": "op('box1')"}
    assert list(dict(got)["p/s1"].items()) == [("sop", "op('box1')"), ("attribscope", "P")]
    text = (tmp_path / "p.tox.dir" / "p" / "s1.parm").read_text(encoding="utf-8")
    assert text.startswith("?\nsop 49 0 op('box1')\nattribscope 0 P\n")


@kb
def test_a_writer_called_without_the_builds_entry_point_still_writes(tmp_path):
    """``_write_operator`` on a builder that settled no design (a test's direct call) has
    no node to ask the engine about: it writes the dictionary it worked out itself."""
    b = ToxBuilder(str(tmp_path), verbose=False)
    b.project_dir = tmp_path
    b._write_operator({"name": "s1", "type": "sopto", "family": "CHOP",
                       "parameters": {"sop": "box1"}}, "p", 0)
    assert (tmp_path / "p" / "s1.parm").read_text(encoding="utf-8").startswith(
        "?\nsop 0 box1\nattribscope 0 P\n")


# ---------------------------------------------------------------------------------------
# Over a corpus: the pass sees what the writer sends through the menu step
# ---------------------------------------------------------------------------------------

def _corpus():
    """(label, design) of every design of scripts/design_corpus that is in the repository,
    and of the corpus file ``TD_DESIGN_CORPUS`` names."""
    import collect
    import handwritten
    rows = [(f"extra:{label}", d) for label, d in handwritten.designs().items()]
    rows += [(source, d) for source, _name, d in collect.rows_from_traces(_REPO_ROOT)]
    rows += [(source, d) for source, _name, d in collect.rows_from_stored_builds(_REPO_ROOT)]
    extra = os.environ.get("TD_DESIGN_CORPUS")
    if extra:
        for line in Path(extra).read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                rows.append((f"{row['source']}#{row['id'][:8]}", row["design"]))
    return rows


def _shown(value):
    return repr(value) if not isinstance(value, dict) else json.dumps(value, sort_keys=True)


def written_twice(folder) -> list:
    """A sentence for each parameter a ``.parm`` file below ``folder`` holds more than once,
    whatever letter case its name is in (ticket 156). Two names that differ only by case
    are two parameters when each is one: a component's own custom parameter (written with
    mode 64 or 113) beside the panel's, or two the KB lists for the operator."""
    said = []
    for path in sorted(Path(folder).rglob("*.parm")):
        lines = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and line != "?":
                lines.setdefault(line.split(" ", 1)[0].lower(), []).append(line)
        if all(len(found) == 1 for found in lines.values()):
            continue
        node = path.with_suffix(".n")
        token = node.read_text(encoding="utf-8").split("\n", 1)[0].strip() if node.exists() else ""
        listed = {p.get("code") for op in param_names.load_kb()["operators"]
                  if menu_index.entry_key(op) == token for p in op.get("parameters") or []}
        for found in lines.values():
            names = [line.split(" ", 1)[0] for line in found]
            real = [n in listed or line.split(" ")[1] in ("64", "113")
                    for n, line in zip(names, found)]
            if len(found) > 1 and (len(set(names)) < len(names) or not all(real)):
                said.append(f"{path.relative_to(folder).as_posix()} ({token}): {found}")
    return said


def compare_one_build(design, as_tox, out):
    """Build ``design`` with the menu step watched; compare, node by node, what reached
    the writer's menu step (``_menu_word``) with what ``menu_step`` yields.

    -> None when the build settled no design (it is refused before the first node), else a
    dict: ``nodes`` compared, ``values`` that reached the menu step, ``own`` of them only
    because of what the build added at write time, and four lists of sentences, each
    empty when all is well:
      ``differ``  the writer sent something else than ``menu_step`` yields, told what the
                  build added and linked
      ``alone``   ``menu_step`` asked about the design alone (as a check asks it) is not
                  that same list less the build's own additions, or an addition is no
                  expression. An addition may take the place of a value the design leaves
                  empty (ticket 174), and of no other
      ``chain``   the builder's own working-out of a dictionary is not ``writer_params``'
      ``twice``   a parameter a file of the build holds more than once (``written_twice``)
      ``missed``  a value the writer sent through the menu step that the pass before the
                  build had not judged, or that was written as another word than its
                  verdict says (tickets 106 and 107)
      ``judged``  td_validate's judgement of the design's menu values is not the build's
                  (the findings and the sentences said once), or the file of a finished
                  build does not hold the word a repair names
    and three counts of the pass: ``checked`` values, ``repaired`` and ``refused``."""
    seen, at, facts, chain, missed = {}, [], {}, [], []
    real_value = tb.ToeBuilderBridge._menu_word
    real_lines = tb.ToeBuilderBridge._param_lines
    real_given = tb.ToeBuilderBridge._writer_params

    def menu_value(self, owner, given, written, value, expression=None):
        seen[at[-1]].append((written, _shown(value)))
        menus = getattr(self, "_menus", None)
        judged = menus is not None and menu_values.is_judged(value, expression)
        verdict = menus.verdict(owner, given, written) if judged else None
        if judged and verdict is None:
            missed.append(f"{owner}.{written}: {_shown(value)} was not judged")
        word = real_value(self, owner, given, written, value, expression)
        if verdict is not None and word != (verdict.word if verdict.kind == "repair"
                                            else str(value)):
            missed.append(f"{owner}.{written}: {_shown(value)} written as {word!r}, the "
                          f"verdict is {verdict.kind} {verdict.word!r}")
        return word

    def param_lines(self, params, td_type, op_type, full_path, container_path, name):
        at.append(full_path)
        seen[full_path] = []
        try:
            return real_lines(self, params, td_type, op_type, full_path, container_path, name)
        except BaseException:
            seen.pop(full_path, None)      # stopped half way: not compared
            raise
        finally:
            at.pop()

    def writer_given(self, op, worked_out, own=None, linked=None):
        got = real_given(self, op, worked_out, own=own, linked=linked)
        node = self._parts.design.node_of(op) if getattr(self, "_parts", None) else None
        if node is None:
            chain.append(f"{op.get('name')}: the build has no node for it")
        else:
            facts[node.path] = (own, linked)
            if list(got.items()) != list(worked_out.items()):
                chain.append(f"{node.path}: the builder worked out {worked_out!r}, "
                             f"writer_params gives {got!r}")
        return got

    if os.path.isdir(out):
        shutil.rmtree(out)                 # each build in a folder of its own, like a real one
    tb.ToeBuilderBridge._menu_word = menu_value
    tb.ToeBuilderBridge._param_lines = param_lines
    tb.ToeBuilderBridge._writer_params = writer_given
    built, refused_with = False, None
    try:
        if as_tox:
            b = ToxBuilder(str(out), verbose=False)
            b._collapse_tox = lambda n: None
            b.build_tox(copy.deepcopy(design), "p")
        else:
            b = tb.ToeBuilderBridge(out, verbose=False)
            b._collapse = lambda n: None
            b.build_from_design(copy.deepcopy(design), "p")
        built = True
    except Exception as stopped:  # noqa: BLE001 -- a refused build: what it wrote is compared
        refused_with = getattr(stopped, "judged", None)
    finally:
        tb.ToeBuilderBridge._menu_word = real_value
        tb.ToeBuilderBridge._param_lines = real_lines
        tb.ToeBuilderBridge._writer_params = real_given
    parts = getattr(b, "_parts", None)
    if parts is None:
        return None
    result = {"nodes": 0, "values": 0, "own": 0, "differ": [], "alone": [], "chain": chain,
              "twice": written_twice(out) if built else [], "missed": missed}
    result.update(_judged_alike(design, b, refused_with, built, as_tox))

    def pair(step):
        return step.written, _shown(step.value)

    for node in parts.design.walk():
        if node.path not in seen and not built:
            continue                        # the build stopped before it wrote this node
        own, linked = facts.get(node.path, (None, None))
        wrote = seen.get(node.path, [])
        steps = list(menu_values.menu_step(node, parts, own=own, linked=linked))
        result["nodes"] += 1
        result["values"] += len(wrote)
        if [pair(s) for s in steps] != wrote:
            result["differ"].append(f"{node.path}: the writer sent {wrote}, menu_step "
                                    f"yields {[pair(s) for s in steps]}")
            continue
        added = [s for s in steps if s.given in (own or {})]
        result["own"] += len(added)
        names = {k.lower() for k in own or {}}
        alone = [pair(s) for s in menu_values.menu_step(node, parts)
                 if s.given.lower() not in names or not param_values.is_empty(s.value)]
        if alone != [pair(s) for s in steps if s not in added] \
                or not all(s.expression for s in added):
            result["alone"].append(f"{node.path}: the writer sent {wrote} (its own: "
                                   f"{[pair(s) for s in added]}), menu_step alone yields "
                                   f"{alone}")
    return result


def _judged_alike(design, b, refused_with, built, as_tox) -> dict:
    """The ``judged`` sentences and the three counts of ``compare_one_build``."""
    from core.format_converter import DesignError, FormatConverter
    theirs = refused_with if refused_with is not None else getattr(b, "_menus", None)
    if theirs is None:                  # the build stopped before the pass
        return {"judged": [], "checked": 0, "repaired": 0, "refused": 0}
    said = []
    try:
        ours = FormatConverter().from_builder(copy.deepcopy(design)).menu_findings
    except (DesignError, OSError):      # td_validate refuses the design before it judges,
        ours = None                     # or has no knowledge base to read it with
    if ours is not None and (ours.findings, ours.notes) != (theirs.findings, theirs.notes):
        said.append(f"td_validate says {[f.message for f in ours.findings]} and {ours.notes}, "
                    f"the build {[f.message for f in theirs.findings]} and {theirs.notes}")
    if (refused_with is not None) != bool(theirs.refused):
        said.append("a refusal that did not stop the build, or a stop without one")
    for found in theirs.findings if built else ():
        if not found.repaired:
            continue
        top = b.project_dir / ("p" if as_tox else "project1")
        written = [key[2] for key in theirs.verdicts
                   if key[:2] == (found.path, found.param_given)]
        lines = (top / f"{found.path}.parm").read_text(encoding="utf-8").split("\n")
        for name in written:
            if f"{name} 0 {found.candidates[0]}" not in lines:
                said.append(f"{found.path}.parm has no line '{name} 0 {found.candidates[0]}'")
    return {"judged": said, "checked": theirs.checked, "refused": len(theirs.refused),
            "repaired": sum(f.repaired for f in theirs.findings)}


def compare_builds(rows, out):
    """``compare_one_build`` over (label, design) rows, both builders: (totals, sentences)."""
    total = {"designs": 0, "builds": 0, "nodes": 0, "values": 0, "own": 0, "checked": 0,
             "repaired": 0, "refused": 0}
    said = {"differ": [], "alone": [], "chain": [], "twice": [], "missed": [], "judged": []}
    for label, design in rows:
        total["designs"] += 1
        for as_tox in (False, True):
            got = compare_one_build(design, as_tox, out)
            if got is None:
                continue
            total["builds"] += 1
            for key in ("nodes", "values", "own", "checked", "repaired", "refused"):
                total[key] += got[key]
            for key in said:
                said[key] += [f"{label} ({'tox' if as_tox else 'toe'}): {d}" for d in got[key]]
    return total, said


@kb
def test_the_pass_sees_what_the_writer_sends_through_the_menu_step(tmp_path):
    """For every node of every design, in both builders: ``menu_step`` yields exactly the
    (written name, value) pairs that reach the writer's menu step, in the same order. The
    only values a check of the design alone does not see are the ones the build adds
    itself at write time (a conversion operator's source from its first wire), each an
    expression. Every value the menu step judges has the verdict of the pass before the
    build, and is written as that verdict says; td_validate's judgement of the design is
    the build's, and the file holds each word a repair names (tickets 106 and 107). And no
    ``.parm`` file holds a parameter twice (ticket 156). Run over a whole corpus with
    ``TD_DESIGN_CORPUS``."""
    total, said = compare_builds(_corpus(), tmp_path / "out")
    print(f"\nmenu step, the writer against menu_step: {total}; "
          + "; ".join(f"{key} {len(found)}" for key, found in said.items()))
    assert total["builds"] > 300 and total["values"] > 300, total
    assert {key: found[:10] for key, found in said.items()} == \
        {"differ": [], "alone": [], "chain": [], "twice": [], "missed": [], "judged": []}


def test_a_parameter_a_file_holds_twice_is_named(tmp_path, fake_kb):
    """The walk above can fail, and knows two parameters from one given twice."""
    def says(token, *lines):
        (tmp_path / "n1.n").write_text(f"{token}\ntile 0 0 1 1\nend\n", encoding="utf-8")
        (tmp_path / "n1.parm").write_text("\n".join(("?", *lines, "?", "")), encoding="utf-8")
        return written_twice(tmp_path)
    assert says("TOP:noise", "period 0 1", "seed 0 1") == []
    assert says("TOP:noise", "period 0 1", "period 0 2") == [
        "n1.parm (TOP:noise): ['period 0 1', 'period 0 2']"]
    assert len(says("TOP:noise", "Period 0 1", "period 0 2")) == 1
    assert says("COMP:container", "align 0 left", "Align 64 left") == []
    assert len(says("COMP:container", "align 0 left", "Align 0 left")) == 1


def test_the_comparison_notices_a_value_the_pass_would_miss(tmp_path, monkeypatch, fake_kb):
    """The test above can fail: a ``menu_step`` that passes a value over is named."""
    design = {"operators": [{"name": "n1", "type": "noise", "family": "TOP",
                             "parameters": {"type": "sparse", "period": 2}}]}
    assert compare_one_build(design, True, tmp_path / "a")["differ"] == []
    real = menu_values.menu_step
    monkeypatch.setattr(menu_values, "menu_step",
                        lambda *a, **k: [s for s in real(*a, **k) if s.written != "type"])
    got = compare_one_build(design, True, tmp_path / "b")
    assert got["values"] == 2 and len(got["differ"]) == 1 and "'type'" in got["differ"][0]


def test_the_comparison_notices_a_value_the_pass_did_not_judge(tmp_path, monkeypatch, fake_kb):
    """And a value the writer sends through the menu step without a verdict of the pass
    is named (the build stops there: test_menu_values_judged.py)."""
    design = {"operators": [{"name": "n1", "type": "noise", "family": "TOP",
                             "parameters": {"type": "sparse", "period": 2}}]}
    assert compare_one_build(design, True, tmp_path / "a")["missed"] == []
    real = tb._MENU.design_findings

    def blind(parts, **more):
        judged = real(parts, **more)
        return judged._replace(verdicts={k: v for k, v in judged.verdicts.items()
                                         if k[2] != "type"})
    monkeypatch.setattr(tb._MENU, "design_findings", blind)
    got = compare_one_build(design, True, tmp_path / "b")
    assert len(got["missed"]) == 1 and got["missed"][0].startswith("n1.type: ")


@kb
def test_the_comparison_notices_a_build_that_judges_another_way(tmp_path, monkeypatch):
    """And a build whose judgement is not td_validate's, or whose file does not hold the
    word of a repair, is named."""
    design = {"operators": [{"name": "c1", "type": "composite", "family": "TOP",
                             "parameters": {"operand": "Hard Light"}}]}
    got = compare_one_build(design, True, tmp_path / "a")
    assert (got["judged"], got["checked"], got["repaired"], got["refused"]) == ([], 1, 1, 0)
    refused = dict(design, operators=[dict(design["operators"][0],
                                           parameters={"operand": "wobble"})])
    got = compare_one_build(refused, False, tmp_path / "r")
    assert (got["judged"], got["repaired"], got["refused"]) == ([], 0, 1)
    with monkeypatch.context() as patch:
        patch.setattr(tb.ToeBuilderBridge, "_menu_word", lambda self, owner, given, written,
                      value, expression=None: str(value))
        got = compare_one_build(design, True, tmp_path / "b")
    assert got["judged"] == ["c1.parm has no line 'operand 0 hardlight'"]
    real = tb.ToeBuilderBridge._judge_menu_values

    def another(self, parts):
        real(self, parts)
        self._menus = self._menus._replace(notes=("Another sentence.",))
    monkeypatch.setattr(tb.ToeBuilderBridge, "_judge_menu_values", another)
    got = compare_one_build(design, True, tmp_path / "c")
    assert len(got["judged"]) == 1 and got["judged"][0].startswith("td_validate says [")


@kb
def test_a_components_custom_values_are_names_it_declares():
    """What ``writer_params`` takes out as custom values is what td_validate knows as the
    component's own names (``custom_pars.declared_names``, ticket 83): one fact."""
    components = taken_out = 0
    for label, design in _corpus():
        for as_tox in (False, True):
            parts = design_parts.settle(design, as_tox=as_tox, root="p" if as_tox else "project1")
            for node in parts.design.walk():
                raw = node.raw
                if not custom_pars.has_custom_pars(raw):
                    continue
                pars, _pages, problems = custom_pars.check_custom_pars(raw, node.name)
                params = node.params_or_none()
                if problems or params is None:
                    continue
                # the operator's own names count (ticket 258): "opacity" beside a declared
                # "Opacity" is the built-in one of a Container COMP
                _entries, rest, problems = custom_pars.value_entries(
                    pars, params, node.name, node.token)
                if problems:
                    continue
                components += 1
                taken = set(params) - set(rest)
                taken_out += len(taken)
                assert taken <= custom_pars.declared_names(raw, params, node.token), \
                    (label, node.path, taken)
                if node.token.startswith("COMP:") and not node.is_palette:
                    assert not taken & set(design_parts.writer_params(node, parts)), label
    print(f"\ncomponents with custom parameters: {components}; values taken out: {taken_out}")
    assert components > 10 and taken_out > 10
