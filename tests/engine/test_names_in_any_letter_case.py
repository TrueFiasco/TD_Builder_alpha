"""Ticket 156: a parameter a design names in another letter case.

A Web Server DAT with ``{"MinProtocol": "tls13"}`` was built with two lines, ``MinProtocol
0 tls13`` and ``minprotocol 0 tls12``: the name step found an operator by a name made from
its type word, which misses every operator whose KB name is made another way ("Web Server
DAT"), so the name went into the file as the design wrote it. TouchDesigner 2025.33550 does
not read a built-in parameter under another letter case at all (seen live on a SOP to POP,
2026-12-23), so the design's value was lost, with the second line or without it.

The rule now: the operator's KB record is found by its build token, a name that fits one of
its parameters but for the letter case is written as that parameter, once, with the
design's value, and the build's ``adjusted`` lines say so. A name spelled exactly is never
changed, a name that fits two parameters is not guessed, and a component's own custom
parameters keep their capital letter.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402

bootstrap.setup()

from core import (design, design_parts, menu_index, menu_values, node_layout,  # noqa: E402
                  param_names)
from meta_agentic.execution import param_name_resolver as resolver  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as tb  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

kb = pytest.mark.requires_kb


def _op(name, token, *codes):
    return {"name": name, "build_token": token,
            "parameters": [{"code": c, "display_name": c} for c in codes]}


# Operators as KB/operators.json lists them, a few parameters each. ``splatformat`` is new
# in TouchDesigner 2025.33550: the KB in use may not list it yet.
_FAKE_KB = {"operators": [
    _op("Web Server DAT", "DAT:webserver", "port", "minprotocol", "callbacks"),
    _op("SOP to POP", "POP:sopto", "sop", "polygons"),
    _op("Alembic In POP", "POP:alembicin", "file", "indexunit", "loadtype", "sampleratemode"),
    _op("Point File In POP", "POP:pointfilein", "file", "splatformat"),
    _op("Texture Map POP", "POP:texturemap", "outsidenearfaru", "outsidenearfarv"),
    _op("SOP to CHOP", "CHOP:sopto", "sop", "attribscope"),
    _op("Noise TOP", "TOP:noise", "period", "seed", "mono", "resolutionw", "resolutionh"),
    _op("GLSL TOP", "TOP:glsl", "pixeldat", "computedat", "outputaccess"),
    _op("GLSL POP", "POP:glsl", "computedat", "outputattrs"),
    _op("Script CHOP", "CHOP:script", "callbacks", "timeslice"),
    _op("Line POP", "POP:line", "divs"),
    _op("Container COMP", "COMP:container", "opacity", "display", "w"),
    # Annotate COMP: a built-in and a custom parameter that differ only by case
    _op("Annotate COMP", "COMP:annotate", "opviewer", "Opviewer", "Titletext"),
]}


@pytest.fixture
def fake_kb(monkeypatch):
    """The name step and the builder read ``_FAKE_KB`` and no file."""
    from paths import kb_operators_path
    monkeypatch.setattr(param_names, "_kb_cache", {str(kb_operators_path()): _FAKE_KB})
    monkeypatch.setattr(param_names, "_param_cache", {})
    monkeypatch.setattr(resolver, "_kb_cache", None)


@pytest.fixture(params=["a made-up KB", pytest.param("the KB in use", marks=kb)])
def any_kb(request):
    """Each case with ``_FAKE_KB`` and with the KB in use, which has gaps the made-up one
    has not: Annotate, Button and Slider COMP carry no build token in KB 0.2.2, and it does
    not list what is new in TouchDesigner 2025.33550."""
    if request.param == "a made-up KB":
        request.getfixturevalue("fake_kb")


def _built(mode, out, *ops):
    """-> (the .parm lines of the first operator, the builder)."""
    given = {"operators": list(ops)}
    if mode == "toe":
        b = tb.ToeBuilderBridge(out, verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(given, "p")
    else:
        b = ToxBuilder(str(out), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(given, "p")
    root = out / ("p.toe.dir/project1" if mode == "toe" else "p.tox.dir/p")
    text = (root / f"{ops[0]['name']}.parm").read_text(encoding="utf-8")
    return [ln for ln in text.splitlines() if ln != "?"], b


def _of(lines, code):
    """The lines of ``code``, whatever letter case they are written in."""
    return [ln for ln in lines if ln.split(" ", 1)[0].lower() == code]


both = pytest.mark.parametrize("mode", ["toe", "tox"])

# ---------------------------------------------------------------------------------------
# The six parameters of the ticket, and any other
# ---------------------------------------------------------------------------------------

SIX = [("webserver", "DAT", "MinProtocol", "tls13"),
       ("sopto", "POP", "Polygons", "alltoclosedlinestrip"),
       ("alembicin", "POP", "IndexUnit", "frames"),
       ("alembicin", "POP", "LoadType", "immediate"),
       ("alembicin", "POP", "SampleRateMode", "custom"),
       ("pointfilein", "POP", "SplatFormat", "ply")]


@both
@pytest.mark.parametrize("op_type, family, given, value", SIX, ids=[s[2] for s in SIX])
def test_the_six_are_in_the_file_once_with_the_designs_value(tmp_path, any_kb, mode, op_type,
                                                             family, given, value):
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": op_type, "family": family,
                                       "parameters": {given: value}})
    code = given.lower()
    assert _of(lines, code) == [f"{code} 0 {value}"]
    assert b.adjusted() == [f"n1: {given} written as {code}"]


@both
@pytest.mark.parametrize("given", ["port", "Port", "PORT", "pOrT"])
def test_any_built_in_parameter_in_any_case(tmp_path, fake_kb, mode, given):
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "webserver", "family": "DAT",
                                       "parameters": {given: 9999}})
    assert _of(lines, "port") == ["port 0 9999"]
    assert b.adjusted() == ([] if given == "port" else [f"n1: {given} written as port"])


@both
def test_an_expression_keeps_the_parameter_it_was_given_for(tmp_path, fake_kb, mode):
    lines, _ = _built(mode, tmp_path, {
        "name": "n1", "type": "webserver", "family": "DAT",
        "parameters": {"Port": {"expr": "absTime.frame", "value": 1}}})
    assert _of(lines, "port") == ["port 49 1 absTime.frame"]


@both
def test_a_texture_map_pop_gets_its_warning(tmp_path, any_kb, mode):
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "texturemap", "family": "POP",
                                       "parameters": {"Outsidenearfaru": 0.5}})
    assert _of(lines, "outsidenearfaru") == ["outsidenearfaru 0 0.5"]
    assert [w for w in b.build_warnings
            if "'n1': TouchDesigner will not keep outsidenearfaru" in w]


@both
def test_a_name_that_matches_nothing_stays_as_written(tmp_path, fake_kb, mode):
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "webserver", "family": "DAT",
                                       "parameters": {"NoSuchThing": 1}})
    assert "NoSuchThing 0 1" in lines and b.adjusted() == []


@kb
def test_every_parameter_of_every_operator_of_the_kb():
    """Each lower-case parameter of each operator, given with a capital first letter and in
    capitals only, is written under its own name. The one exception is an alias, which
    comes first: Circle TOP's ``radius``."""
    operators = param_names.load_kb()["operators"]
    asked, wrong = 0, []
    for op in operators:
        token = menu_index.entry_key(op)
        family, _, kind = token.partition(":")
        codes = {p["code"] for p in op.get("parameters") or [] if p.get("code")}
        alone = collections.Counter(c.lower() for c in codes)
        for code in sorted(codes) if token else ():
            for given in {code, code[:1].upper() + code[1:], code.upper()}:
                if given != code and alone[code.lower()] > 1:
                    continue                       # fits two: the test below
                asked += 1
                got = param_names.written_name(kind, token, given, {given.lower()})
                if got != code and (token, code) != ("TOP:circle", "radius"):
                    wrong.append((token, given, got))
    assert asked > 40000 and not wrong, wrong[:20]


# ---------------------------------------------------------------------------------------
# What must not be renamed
# ---------------------------------------------------------------------------------------

@both
def test_a_components_own_custom_parameter_keeps_its_capital(tmp_path, fake_kb, mode):
    """``Opacity`` is this component's own, ``opacity`` the panel's: two parameters."""
    lines, b = _built(mode, tmp_path, {
        "name": "c1", "type": "container", "family": "COMP",
        "customPars": [{"name": "Opacity", "style": "Float", "page": "A"},
                       {"name": "Speed", "style": "Float", "page": "A"}],
        "parameters": {"Opacity": 0.3, "opacity": 0.7, "Speed": 2, "Display": False}})
    assert _of(lines, "opacity") == ["opacity 0 0.7", "Opacity 64 0.3"]
    assert _of(lines, "speed") == ["Speed 64 2"]
    assert _of(lines, "display") == ["display 0 off"]
    assert b.adjusted() == ["c1: Display written as display"]


def test_a_name_spelled_exactly_wins_and_one_that_fits_two_is_not_guessed(any_kb):
    def name(given):
        return param_names.written_name("annotate", "COMP:annotate", given, {given.lower()})
    assert [name(g) for g in ("opviewer", "Opviewer")] == ["opviewer", "Opviewer"]
    assert name("OPVIEWER") == "OPVIEWER"
    assert name("titletext") == name("TitleText") == "Titletext"   # its real code


@both
def test_the_two_viewers_of_an_annotate_comp_are_two_lines(tmp_path, any_kb, mode):
    lines, b = _built(mode, tmp_path, {
        "name": "a1", "type": "annotate", "family": "COMP",
        "parameters": {"opviewer": "./annotation", "Opviewer": "noise1"}})
    assert _of(lines, "opviewer") == ["opviewer 0 ./annotation", "Opviewer 0 noise1"]
    assert b.adjusted() == [] and not [w for w in b.build_warnings if "more than once" in w]


@pytest.mark.parametrize("token, given, code", [
    ("COMP:button", "ButtonType", "buttontype"), ("COMP:slider", "SliderType", "slidertype"),
    ("COMP:annotate", "opviewerdisplay", "Opviewerdisplay")])
@kb
def test_an_operator_whose_kb_record_has_no_build_token(token, given, code):
    family, _, kind = token.partition(":")
    assert param_names.written_name(kind, token, given, {given.lower()}) == code
    assert code in param_names.codes_of(token).get(code.lower(), ())


def test_what_the_builder_measured_itself_needs_no_kb():
    """The builder's own two tables name parameters KB 0.2.2 does not list."""
    own = [(t, line[0]) for t, lines in tb.WRITTEN_WHEN_LEFT_OUT.items() for line in lines
           if line[2]] + [(t, c) for t, codes in tb.NOT_KEPT_FROM_FILE.items() for c in codes]
    assert sorted(own) == sorted((t, c) for t, codes in param_names.MEASURED_CODES.items()
                                 for c in codes)


def test_without_a_kb_a_name_stays_as_given(monkeypatch, tmp_path):
    def gone(path=None):
        raise FileNotFoundError("no KB")
    monkeypatch.setattr(param_names, "load_kb", gone)
    assert param_names.written_name("webserver", "DAT:webserver", "Port", {"port"},
                                    lambda t, f, p: p) == "Port"


# ---------------------------------------------------------------------------------------
# One line for each parameter
# ---------------------------------------------------------------------------------------

@both
@pytest.mark.parametrize("parameters, kept", [
    ({"Period": 5, "period": 3}, 3), ({"period": 3, "Period": 5}, 5),
    ({"PERIOD": 1, "Period": 2, "period": 3}, 3)])
def test_a_parameter_given_twice_is_written_once(tmp_path, fake_kb, mode, parameters, kept):
    """The last one counts: TouchDesigner reads the last line of a parameter that has two,
    so this is what a build with both lines gave."""
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "noise", "family": "TOP",
                                       "parameters": parameters})
    assert _of(lines, "period") == [f"period 0 {kept}"]
    said = [w for w in b.build_warnings if "period" in w]
    shown = ", ".join(f'"{name}": {value}' for name, value in parameters.items())
    assert said == [f"'n1': the parameter period is given more than once: {shown}. Only the "
                    f'last, "{list(parameters)[-1]}", counts.']


@both
def test_a_value_and_an_expression_under_two_spellings_are_not_mixed(tmp_path, fake_kb, mode):
    """The last one gives the whole line (ticket 211)."""
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "noise", "family": "TOP",
                                       "parameters": {"Period": 3},
                                       "expressions": {"period": "absTime.seconds"}})
    assert _of(lines, "period") == ["period 49 0 absTime.seconds"]
    assert len([w for w in b.build_warnings if "more than once" in w]) == 1


def _unchecked(builder):
    return [w for w in builder.build_warnings if w.startswith("Written unchecked")]


@both
def test_a_raw_value_is_written_under_the_parameters_own_name(tmp_path, fake_kb, mode):
    """``{"raw": X}`` (ticket 105) skips the checks of the value, never those of the name."""
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "noise", "family": "TOP",
                                       "parameters": {"Period": {"raw": "a word"}}})
    assert _of(lines, "period") == ['period 0 "a word"']
    assert "n1: Period written as period" in b.adjusted()
    assert _unchecked(b) == ["Written unchecked, as asked: n1.Period."]


@both
@pytest.mark.parametrize("params, line, unchecked", [
    ({"Period": {"raw": 5}, "period": 3}, "period 0 3", []),
    ({"Period": 3, "period": {"raw": 5}}, "period 0 5",
     ["Written unchecked, as asked: n1.period."]),
], ids=["raw first", "raw last"])
def test_a_raw_value_and_another_for_one_parameter_are_one_line(tmp_path, fake_kb, mode, params,
                                                                line, unchecked):
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "noise", "family": "TOP",
                                       "parameters": params})
    assert _of(lines, "period") == [line]
    assert len([w for w in b.build_warnings if "period is given more than once" in w]) == 1
    assert _unchecked(b) == unchecked


@both
def test_a_component_of_a_list_given_again_is_written_once(tmp_path, fake_kb, mode):
    lines, b = _built(mode, tmp_path, {"name": "n1", "type": "noise", "family": "TOP",
                                       "parameters": {"t": [1, 2, 3], "tx": 9}})
    assert lines == ["ty 0 2", "tz 0 3", "tx 0 9"]
    assert [w for w in b.build_warnings if "'n1'" in w and "tx" in w]


def test_a_check_judges_the_value_that_is_written(fake_kb):
    """``menu_step`` yields what reaches the file, not the value that is dropped."""
    parts = design_parts.settle({"operators": [
        {"name": "n1", "type": "webserver", "family": "DAT",
         "parameters": {"MinProtocol": "tls13", "minprotocol": "tls11"}}]})
    node = next(iter(parts.design.walk()))
    assert [(s.written, s.value) for s in menu_values.menu_step(node, parts)] == [
        ("minprotocol", "tls11")]


@both
def test_an_empty_link_and_the_helper_the_build_docks_share_one_line(tmp_path, fake_kb, mode):
    lines, b = _built(mode, tmp_path, {"name": "g1", "type": "glsl", "family": "TOP",
                                       "parameters": {"pixeldat": ""}})
    assert _of(lines, "pixeldat") == ["pixeldat 0 g1_pixel"]
    assert not [w for w in b.build_warnings if "more than once" in w]


# ---------------------------------------------------------------------------------------
# A parameter the builder looks for itself is found in any letter case
# ---------------------------------------------------------------------------------------

_TEXT = {"name": "own1", "type": "text", "family": "DAT", "text": "x"}
_UNIFORM = {"uniforms": [{"name": "uTime", "type": "float", "value": 1.0}]}


@both
@pytest.mark.parametrize("op, given, value", [
    ({"type": "sopto", "family": "CHOP"}, "AttribScope", "N"),
    ({"type": "glsl", "family": "POP"}, "OutputAttrs", "N"),
    ({"type": "glsl", "family": "POP"}, "ComputeDat", "own1"),
    ({"type": "glsl", "family": "TOP"}, "PixelDat", "own1"),
    ({"type": "glsl", "family": "TOP", **_UNIFORM}, "PixelDat", "own1"),
    ({"type": "glsl", "family": "TOP", **_UNIFORM}, "ComputeDat", "own1"),
    ({"type": "script", "family": "CHOP"}, "Callbacks", "own1"),
    ({"type": "webserver", "family": "DAT"}, "CallBacks", "own1"),
], ids=lambda v: v if isinstance(v, str) else v["type"] + v["family"] + str("uniforms" in v))
def test_the_builders_own_value_never_replaces_the_designs(tmp_path, fake_kb, mode, op, given,
                                                           value):
    code = given.lower()
    lines, b = _built(mode, tmp_path, dict(op, name="n1", parameters={given: value}), _TEXT)
    assert _of(lines, code) == [f"{code} 0 {value}"]
    assert f"n1: {given} written as {code}" in b.adjusted()
    # the build docks no helper of its own for a link the design sets
    helper = {"pixeldat": "n1_pixel", "computedat": "n1_compute", "callbacks": "n1_callbacks"}
    assert not list(tmp_path.rglob(helper.get(code, "none") + ".n"))


def test_the_layout_plans_no_helper_for_a_link_named_in_another_case():
    specs = {"CHOP:script": [{"suffix": "_callbacks", "dat": "text", "role": "callbacks",
                              "host_param": "callbacks"}]}
    for given in ("callbacks", "Callbacks", "CALLBACKS"):
        op = {"name": "s1", "type": "script", "family": "CHOP", "parameters": {given: "own1"}}
        assert node_layout.docked_children(op, "s1", "CHOP:script", specs) == [], given


@pytest.mark.parametrize("raw", [False, True], ids=["plain", "raw"])
@pytest.mark.parametrize("given", ["connectorder", "ConnectOrder", "CONNECTORDER"])
def test_the_order_of_a_components_inputs_is_read_in_any_case(given, raw):
    """Which In op a wire reaches follows the In ops' ``connectorder``: ``in2`` is first."""
    ins = [{"name": n, "type": "in", "family": "TOP",
            "parameters": {given: {"raw": order} if raw else order}}
           for n, order in (("in1", 5), ("in2", 1))]
    comp = {"name": "fx", "type": "base", "family": "COMP", "operators": ins}
    ins, _outs = design.connectors(comp)
    assert [c["name"] for c in ins] == ["in2", "in1"]


@both
def test_a_point_named_in_capitals_is_said_too(tmp_path, fake_kb, mode):
    lines, b = _built(mode, tmp_path, {"name": "l1", "type": "line", "family": "POP",
                                       "parameters": {"PT0POSX": 2}})
    assert [ln.split()[2] for ln in _of(lines, "pt0posx")] == ["2"]
    assert b.adjusted() == ["l1: PT0POSX written as pt0posx"]


def test_the_two_lookups_read_one_list(fake_kb):
    """``kb_lists_parameter`` (ticket 100) and the name step ask the same codes."""
    assert resolver.kb_lists_parameter("DAT:webserver", "minprotocol")
    assert not resolver.kb_lists_parameter("DAT:webserver", "MinProtocol")
    assert not resolver.kb_lists_parameter("DAT:nosuch", "minprotocol")
    json.dumps(sorted(param_names.codes_of("DAT:webserver")))
