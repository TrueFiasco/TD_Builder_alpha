"""``{"raw": X}``: a parameter value written as it is (ticket 105).

A design gives a value this way when TouchDesigner really takes it and the build would
change it, or, once the menu check refuses values (tickets 106 and 107), would not write
it. X is one text or one number. It is written with no map, no repair and no judgement,
and the build names every parameter given this way in one entry of ``warnings``.

The form is defined once, in ``core/param_values.py``. Everything that reads a parameter
value asks that definition; each reader has a test here.
"""
from __future__ import annotations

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

from core import (custom_pars, design, design_parts, item_lists, menu_values,  # noqa: E402
                  node_layout, param_names, param_values, wires)
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

kb = pytest.mark.requires_kb
FRAG = "out vec4 fragColor;\nvoid main(){ fragColor = vec4(1.0); }\n"


def op(name, kind, family, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def raw(value):
    return {"raw": value}


def settled(*ops, as_tox=False, **more):
    return design_parts.settle({"operators": list(ops), **more}, as_tox=as_tox,
                               root="p" if as_tox else "project1")


def build(folder, network, as_tox=False):
    """-> (the builder, {operator: its .parm lines}); the design is not written to."""
    given = copy.deepcopy(network)
    if as_tox:
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda n: None
        b.build_tox(network, "p")
        top = Path(folder) / "p.tox.dir" / "p"
    else:
        b = tb.ToeBuilderBridge(folder, verbose=False)
        b._collapse = lambda n: None
        b.build_from_design(network, "p")
        top = Path(folder) / "p.toe.dir" / "project1"
    assert network == given
    lines = {p.relative_to(top).as_posix()[:-5]: [x for x in p.read_text(
        encoding="utf-8").splitlines() if x != "?"] for p in top.rglob("*.parm")}
    return b, lines


def unchecked(b):
    return [w for w in b.build_warnings if w.startswith("Written unchecked")]


# ---------------------------------------------------------------------------------------
# The one definition
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", ["Hard Light", "", "me.digits", "on", 3, 0, 2.5, -1])
def test_one_text_or_one_number_is_the_value_itself(value):
    assert param_values.is_raw(raw(value))
    assert param_values.plain(raw(value)) == value
    assert param_values.raw_problem("n1", "period", raw(value)) is None
    # read by the writer: the value, no expression, never taken for one
    assert param_values.value_and_expr("n1", "period", raw(value)) == (value, None, False)


@pytest.mark.parametrize("value", [3, "me.digits", None, [1, 2], {"value": 3},
                                   {"expr": "me.digits"}, {"x": 1}, {}])
def test_every_other_value_is_left_alone(value):
    assert not param_values.is_raw(value)
    assert param_values.plain(value) is value
    assert param_values.raw_problem("n1", "period", value) is None


@pytest.mark.parametrize("value", [
    raw(None), raw(True), raw(False), raw([1, 2]), raw({"value": 1}), raw(raw(1)),
    {"raw": 1, "value": 2}, {"raw": "a", "expr": "me.digits"}, {"raw": 1, "mode": "constant"},
    {"value": raw(1)}, {"expr": "me.digits", "value": raw(1)}])
def test_any_other_shape_is_refused_with_a_sentence_that_shows_the_form(value):
    said = param_values.raw_problem("n1", "period", value)
    assert said.startswith("'n1': parameter 'period' is {") and '{"raw": "word"}' in said
    assert not param_values.is_raw(value)
    with pytest.raises(ValueError) as e:
        param_values.value_and_expr("n1", "period", value)
    assert str(e.value) == said


def test_a_toggle_and_a_list_are_told_what_to_write_instead():
    assert '{"raw": "on"}' in param_values.raw_problem("n1", "mono", raw(True))
    assert "each component" in param_values.raw_problem("n1", "t", raw([1, 2, 3]))


# ---------------------------------------------------------------------------------------
# Refused before anything is written, by td_validate's half and the build alike
# ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("params", [{"period": raw(True)}, {"period": {"raw": 1, "value": 2}},
                                    {"t": [1, raw([2]), 3]}])
@pytest.mark.parametrize("where", ["params", "parameters"])
def test_a_malformed_form_is_a_problem_of_the_design(params, where, tmp_path):
    bad = op("n1", "noise", "TOP", **{where: params})
    for nested in (settled(bad), settled(op("b1", "base", "COMP", operators=[bad])),
                   settled(op("b1", "base", "COMP"), dict(bad, parent="b1"), as_tox=True)):
        assert len(nested.problems) == 1 and nested.problems[0].startswith("'n1': parameter '")
    with pytest.raises(ValueError, match='"raw": "word"'):
        build(tmp_path / "out", {"operators": [bad]})
    assert not list((tmp_path / "out").rglob("*.parm"))


def test_an_expression_listed_for_a_raw_parameter_is_refused():
    parts = settled(op("n1", "noise", "TOP", parameters={"period": raw(2)},
                       expressions={"period": "me.digits"}))
    assert len(parts.problems) == 1 and "stands alone" in parts.problems[0]


def test_a_parameter_that_is_called_raw_is_no_raw_value():
    """TUIO In DAT has one: ``{"raw": ...}`` is then the whole parameter object."""
    for params, wrote in (({"raw": True}, (menu_values.STEP, True)),
                          ({"raw": raw("on")}, (menu_values.RAW, "on"))):
        parts = settled(op("t1", "tuioin", "DAT", parameters=params))
        node = next(iter(parts.design.walk()))
        assert not parts.problems and node.params_or_none() == params
        entry, = walk(design_parts.writer_params(node, parts), "DAT:tuioin")
        assert (entry.written, entry.kind, entry.value) == ("raw",) + wrote
    assert menu_values.written_unchecked(parts, resolve=lambda t, f, n: n) == ["t1.raw"]


# ---------------------------------------------------------------------------------------
# The writer
# ---------------------------------------------------------------------------------------

def walk(params, token="TOP:noise", resolve=lambda t, f, n: n):
    return list(menu_values.entries(params, token, token.split(":")[1], "n1", resolve=resolve))


def test_the_walk_marks_a_raw_value_and_the_menu_step_never_gets_it():
    renamed = walk({"Type": raw("Sparse")}, resolve=lambda t, f, n: n.lower())
    assert [(e.kind, e.given, e.written, e.value, e.expression) for e in renamed] == [
        (menu_values.RAW, "Type", "type", "Sparse", None)]
    # never promoted to an expression
    assert walk({"period": raw("me.digits")})[0].expression is None
    # a name that is no parameter is left out, raw or not
    assert walk({"No Such": raw(1)})[0].kind == menu_values.NO_LABEL
    parts = settled(op("n1", "noise", "TOP", parameters={"type": raw("Sparse"), "seed": 2}))
    node = next(iter(parts.design.walk()))
    steps = menu_values.menu_step(node, parts, resolve=lambda t, f, n: n)
    assert [s.given for s in steps] == ["seed"]


@kb
@pytest.mark.parametrize("as_tox", [False, True])
def test_the_value_is_written_as_it_is(tmp_path, as_tox):
    b, lines = build(tmp_path, {"operators": [
        op("c1", "composite", "TOP", parameters={"operand": raw("Hard Light")})]}, as_tox)
    assert 'operand 0 "Hard Light"' in lines["c1"]
    assert b.adjusted() == []
    assert unchecked(b) == ["Written unchecked, as asked: c1.operand."]


@kb
def test_the_same_value_without_the_form_is_mapped_as_before(tmp_path):
    b, lines = build(tmp_path, {"operators": [
        op("l1", "lfo", "CHOP", parameters={"wavetype": "Sine"}),
        op("l2", "lfo", "CHOP", parameters={"wavetype": raw("Sine")})]})
    assert "wavetype 0 sin" in lines["l1"] and "wavetype 0 Sine" in lines["l2"]
    assert len(b.adjusted()) == 1 and b.adjusted()[0].startswith("l1:")
    assert unchecked(b) == ["Written unchecked, as asked: l2.wavetype."]


@kb
def test_the_name_is_still_resolved(tmp_path):
    b, lines = build(tmp_path, {"operators": [
        op("l1", "lfo", "CHOP", parameters={"type": raw("Sine"), "freq": raw(2.5)}),
        op("n1", "noise", "TOP", parameters={"No Such Label": raw(3)})]})
    assert "wavetype 0 Sine" in lines["l1"] and "frequency 0 2.5" in lines["l1"]
    # a rename is said, as for any parameter; the value is not in it
    assert sorted(b.adjusted()) == ["l1: freq written as frequency",
                                    "l1: type written as wavetype"]
    # a parameter that was left out was not written unchecked
    assert unchecked(b) == ["Written unchecked, as asked: l1.type, l1.freq."]


@kb
def test_no_text_turns_into_an_expression_a_toggle_word_or_a_menu_token(tmp_path):
    _b, lines = build(tmp_path, {"operators": [op("n1", "noise", "TOP", parameters={
        "period": raw("me.digits"), "mono": raw("TRUE"), "type": raw("Add"),
        "seed": raw(""), "t": [raw("Over"), 2, {"expr": "me.digits"}],
        "resolution": [raw(64), 32]})]})
    got = lines["n1"]
    assert {"period 0 me.digits", "mono 0 TRUE", "type 0 Add", 'seed 0 ""', "tx 0 Over",
            "ty 0 2", "tz 49 0 me.digits", "resolutionw 0 64", "resolutionh 0 32"} <= set(got)


@kb
def test_the_numbered_list_form(tmp_path):
    _b, lines = build(tmp_path, {"operators": [
        op("m1", "math", "CHOP", parameters={"fromrange": [raw("Add"), 1]})]})
    assert {"fromrange1 0 Add", "fromrange2 0 1"} <= set(lines["m1"])


@kb
def test_containers_component_parameters_and_the_parent_form(tmp_path):
    network = {"containers": [{"name": "k1", "parameters": {"align": raw("Left to Right")},
                               "operators": [op("n1", "null", "TOP")]}]}
    b, lines = build(tmp_path / "a", network)
    assert 'align 0 "Left to Right"' in lines["k1"]
    assert unchecked(b) == ["Written unchecked, as asked: k1.align."]
    network = {"operators": [{"name": "k1", "type": "container",
                              "parameters": {"align": raw("Left to Right")}},
                             op("n1", "null", "TOP", parent="k1")]}
    b, lines = build(tmp_path / "b", network, as_tox=True)
    assert any('align 0 "Left to Right"' in got for got in lines.values()) or \
        'align 0 "Left to Right"' in (tmp_path / "b" / "p.tox.dir" / "p.parm").read_text(
            encoding="utf-8")
    assert unchecked(b) == ["Written unchecked, as asked: k1.align."]


# ---------------------------------------------------------------------------------------
# The sentence
# ---------------------------------------------------------------------------------------

def test_the_sentence_names_eight_places_and_counts_the_rest():
    names = [f"n{i}.period" for i in range(1, 14)]
    assert menu_values.unchecked_sentence([]) is None
    assert menu_values.unchecked_sentence(names[:2]) == (
        "Written unchecked, as asked: n1.period, n2.period.")
    assert menu_values.unchecked_sentence(names[:8]) == (
        f"Written unchecked, as asked: {', '.join(names[:8])}.")
    assert menu_values.unchecked_sentence(names) == (
        f"Written unchecked, as asked: {', '.join(names[:8])}, and 5 more.")


def test_every_raw_parameter_is_named_once_in_the_designs_order():
    same = lambda t, f, n: n  # noqa: E731 -- no name step here
    parts = settled(
        op("b1", "base", "COMP", parameters={"x": raw(1)}, operators=[
            op("n1", "noise", "TOP", parameters={"seed": 1, "t": [raw(1), raw(2), 3]})]),
        op("n2", "noise", "TOP", parameters={"No Such": raw(1), "type": raw("a")}),
        # none of a palette component's parameters is written
        {"name": "a1", "palette": "audioAnalysis", "parameters": {"Gain": raw(2)}},
        # a DAT that names its file: the build writes the link itself, or drops it
        op("d1", "text", "DAT", parameters={"file": "a.txt", "syncfile": raw(1),
                                             "language": raw("glsl")}))
    assert not parts.problems
    names = menu_values.written_unchecked(parts, resolve=same)
    assert names == ["b1.x", "n1.t", "n2.type", "d1.language"]


# ---------------------------------------------------------------------------------------
# Every other reader of a parameter value
# ---------------------------------------------------------------------------------------

_PARS = [{"name": "Mode", "type": "menu", "menuNames": ["a", "b"], "menuLabels": ["A", "B"]},
         {"name": "Speed", "type": "float"}, {"name": "On", "type": "toggle"},
         {"name": "Tint", "type": "rgb"}, {"name": "Note", "type": "str"}]


def test_a_components_custom_values():
    pars, _pages, problems = custom_pars.check_custom_pars(
        op("b1", "base", "COMP", customPars=_PARS), "b1")
    assert not problems
    entries, rest, problems = custom_pars.value_entries(pars, {
        "Mode": raw("A"), "Speed": raw(2), "On": raw(1), "Tint": [raw(1), 0, 0],
        "Note": raw("x y"), "w": raw(3)}, "b1")
    assert not problems and rest == {"w": raw(3)}
    mode = custom_pars.CPARM_CONSTANT_MODE
    # "A" is a label: without the form it is written as the word "a"
    assert ("Mode", mode, "A", None) in entries and ("Speed", mode, 2, None) in entries
    assert ("On", mode, 1, None) in entries and ("Note", mode, "x y", None) in entries
    assert [e[2] for e in entries if e[0].startswith("Tint")] == [1, 0, 0]
    # a word the design's own menu lacks is written too, as asked
    entries, _rest, problems = custom_pars.value_entries(pars, {"Mode": raw("zz")}, "b1")
    assert not problems and entries[0][2] == "zz"
    for bad in (raw(True), {"raw": 1, "value": 2}):
        assert custom_pars.value_entries(pars, {"Speed": bad}, "b1")[2]


def test_a_custom_value_is_written_and_named(tmp_path):
    b, lines = build(tmp_path, {"operators": [
        op("b1", "base", "COMP", customPars=_PARS, parameters={"Mode": raw("zz")})]})
    assert any(line.split()[0] == "Mode" and line.split()[2] == "zz" for line in lines["b1"])
    assert unchecked(b) == ["Written unchecked, as asked: b1.Mode."]


def test_a_connectors_order():
    assert design.connector_key({"name": "in1", "parameters": {"connectorder": raw(3)}})[0] == 3
    assert design.connector_key({"name": "in1", "parameters": {"connectorder": raw("2")}})[0] == 2
    ins, _outs = design.connectors({"name": "b1", "operators": [
        op("in1", "in", "TOP", parameters={"connectorder": raw(2)}),
        op("in2", "in", "TOP", parameters={"connectorder": 1})]})
    assert [i["name"] for i in ins] == ["in2", "in1"]


def test_the_items_of_a_list_operator():
    _cparm, _rest, values, errors, _warnings = item_lists.take(
        "POP:line", {"pt": raw(3), "pt0posx": raw(4)}, "l1")
    assert not errors and ("pt0posx", raw(4)) in [tuple(v) for v in values]
    assert item_lists._plain(raw("on")) == "on" and item_lists._plain(raw(2.0)) == "2"


def test_the_names_a_value_mentions_and_the_size_of_a_layer_mix():
    assert "other" in wires.parameter_names(op("n1", "null", "TOP",
                                               parameters={"top": raw("../other")}))
    mix = op("m1", "layermix", "TOP", parameters={"size": raw("outputres")})
    assert wires.layer_mix_note("m1", mix) is None
    assert wires.layer_mix_note("m1", dict(mix, parameters={"size": raw("firstinput")}))


def test_a_link_to_a_helper_dat():
    specs = {"TOP:glsl": [{"role": "pixel", "suffix": "_pixel", "dat": "text",
                           "host_param": "pixeldat"}]}
    text = op("g1", "glsl", "TOP", pixel_shader=FRAG, parameters={"pixeldat": raw("my_px")})
    # the text is written in the DAT the link names, as with the plain name
    assert node_layout.docked_children(text, "g1", "TOP:glsl", specs) == [(0, "my_px")]
    # without a text of its own the link is the design's business
    assert node_layout.docked_children(
        op("g1", "glsl", "TOP", parameters={"pixeldat": raw("my_px")}),
        "g1", "TOP:glsl", specs) == []
    # an empty link given raw stays empty: no helper is docked over it
    empty = op("g1", "glsl", "TOP", parameters={"pixeldat": raw("")})
    assert node_layout.docked_children(empty, "g1", "TOP:glsl", specs) == []
    parts = design_parts.settle({"operators": [text]}, specs=specs)
    assert not parts.problems and "my_px" in str(parts.docked_as)
    parts = design_parts.settle({"operators": [dict(empty, pixel_shader=FRAG)]}, specs=specs)
    assert len(parts.problems) == 1 and "pixeldat" in parts.problems[0]


@kb
@pytest.mark.parametrize("uniforms", [None, {"uA": 1.5}])
def test_a_raw_link_of_a_glsl_top(tmp_path, uniforms):
    more = {"uniforms": uniforms} if uniforms else {}
    b, lines = build(tmp_path, {"operators": [
        op("g1", "glsl", "TOP", parameters={"pixeldat": raw("my_px"), "computedat": raw("")},
           **more), op("my_px", "text", "DAT", text=FRAG)]})
    assert [x for x in lines["g1"] if x.startswith(("pixeldat", "computedat"))] == [
        "pixeldat 0 my_px", 'computedat 0 ""']
    assert unchecked(b) == ["Written unchecked, as asked: g1.pixeldat, g1.computedat."]


@kb
@pytest.mark.parametrize("own_first", [True, False])
def test_a_raw_empty_link_is_not_linked_to_the_designs_own_dat(tmp_path, own_first):
    """The design's DAT of the helper's name is linked when the link is left out (ticket
    160), not when the design asks for an empty one."""
    own = op("g1_compute", "text", "DAT", text=FRAG)
    for i, (params, line) in enumerate((({}, "computedat 0 g1_compute"),
                                        # (in a mode that does not run it: ticket 337)
                                        ({"computedat": raw(""), "mode": "vertexpixel"},
                                         'computedat 0 ""'))):
        host = op("g1", "glsl", "TOP", parameters=params)
        _b, lines = build(tmp_path / str(i), {"operators": [own, host] if own_first else [host, own]})
        assert [x for x in lines["g1"] if x.startswith("computedat")] == [line]


@kb
def test_an_external_components_inner_component(tmp_path):
    b, lines = build(tmp_path, {"operators": [
        {"name": "c1", "external_tox": "comps/x.tox", "parameters": {"subcompname": raw("in")}}]})
    assert "subcompname 0 in" in lines["c1"]
    assert unchecked(b) == ["Written unchecked, as asked: c1.subcompname."]


# ---------------------------------------------------------------------------------------
# td_validate and td_convert
# ---------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def stack():
    from api.validate import build_validation_stack
    return build_validation_stack()


@kb
@pytest.mark.parametrize("where", ["params", "parameters"])
@pytest.mark.parametrize("params", [{"type": raw("Sparse")}, {"seed": raw(3)},
                                    {"t": [raw(1), 2, 3]}])
def test_td_validate_gives_no_error_for_the_form(stack, params, where):
    _registry, converter, validator = stack
    report = validator.validate(converter.from_builder(
        {"operators": [op("n1", "noise", "TOP", **{where: copy.deepcopy(params)})]}), "p")
    assert report.valid, [e.message for e in report.get_errors()]


@kb
def test_td_validate_still_checks_the_name_and_refuses_a_malformed_form(stack):
    _registry, converter, validator = stack
    report = validator.validate(converter.from_builder(
        {"operators": [op("n1", "noise", "TOP", params={"nosuch": raw(1)})]}), "p")
    assert any("nosuch" in e.message for e in report.get_errors())
    with pytest.raises(ValueError) as e:
        converter.from_builder({"operators": [op("n1", "noise", "TOP",
                                                 parameters={"seed": raw(True)})]})
    assert '"raw": "word"' in str(e.value)


@kb
def test_td_convert_keeps_the_form(stack):
    _registry, converter, _validator = stack
    network = converter.from_builder(
        {"operators": [op("n1", "noise", "TOP", params={"type": raw("Sparse")})]})
    there = json.loads(json.dumps(converter.to_builder(network)))
    node = (there.get("operators") or there.get("nodes"))[0]
    assert node["params"]["type"] == raw("Sparse")
    again = converter.from_canonical(converter.to_canonical(network))
    assert again.operators[0].parameters["type"] == raw("Sparse")
