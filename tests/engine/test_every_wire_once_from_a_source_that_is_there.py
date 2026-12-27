"""Ticket 279: every wire of a design is in the file once, from a source that is there.

Four kinds of wire passed both tools and were wrong in the file:

- out of an Out op a loaded component does not have (``ext/out7``), into a component of the
  design: written as it stood, where the same wire into an ordinary operator is refused;
- given in an operator's ``inputs`` and again in ``connections``: written twice. It is one
  wire now, and both tools say so in one sentence (``wires.once``);
- one source wired in twice in a component's own list: written once, at the top level twice;
- past the last input, excused by any parameter that mentions the source. Only a parameter
  that takes an operator excuses it (``wires.may_name_a_source``).

KB-free but for the tests marked ``requires_kb``: only the KB knows which parameter takes an
operator.
"""
import copy
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import menu_index  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402
from validation.td_rules_validator import TDRulesValidator  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
LEVELS = pytest.mark.parametrize("path", ["", "w", "x/w"], ids=["top", "one down", "two down"])


@pytest.fixture(autouse=True)
def _names_without_the_kb(monkeypatch):
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, ops=(), conns=(), **kw):
    return _op(name, "base", "COMP", operators=list(ops), connections=list(conns), **kw)


def _wire(src, dst, **kw):
    return {"from": src, "to": dst, **kw}


def _at(path, ops, conns=()):
    """The operators and wires at this path, "" for the top level."""
    ops, conns = copy.deepcopy(list(ops)), copy.deepcopy(list(conns))
    for name in reversed([p for p in path.split("/") if p]):
        ops, conns = [_comp(name, ops, conns)], []
    return {"operators": ops, "connections": conns}


def _build(folder, design, mode):
    folder = Path(folder) / mode
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "two.tox").write_bytes(b"stub")
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = bridge.ToeBuilderBridge(folder, verbose=False)
        b._collapse = lambda name: None
        b.build_from_design(copy.deepcopy(design), "p")
    return b, folder


def _rows(folder, name, suffix=".n"):
    """The wires written into an operator, or (``.network``) into a component."""
    file, = folder.rglob(name + suffix)
    block = file.read_text(encoding="utf-8").partition("inputs\n{\n")[2].partition("}")[0]
    return [" ".join(row.split()) for row in block.splitlines() if re.match(r"\s*\d", row)]


def _network(design):
    return FormatConverter(registry=object()).from_builder(copy.deepcopy(design))


def _said(design):
    """What td_validate warns of a wire given in two lists: (sentence, place)."""
    report = TDRulesValidator(registry=object()).validate(_network(design))
    return [(w.message, w.location) for w in report.warnings
            if w.code == "WIRE_GIVEN_IN_TWO_LISTS"]


def _both_say(tmp_path, design, mode):
    """The one sentence of both tools about wires given in two lists, and the built folder."""
    (sentence, place), = _said(design)
    builder, folder = _build(tmp_path, design, mode)
    assert builder.build_warnings.count(sentence) == 1
    return sentence, place, folder


def _both_refuse(tmp_path, design, words, mode):
    with pytest.raises(DesignError) as said:
        _network(design)
    assert len(said.value.problems) == 1 and words in said.value.problems[0]
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    assert str(stopped.value) == said.value.problems[0]
    assert not list(tmp_path.rglob("*.n"))


# --------------------------------------------------------------------------------------
# An Out op a loaded component does not have
# --------------------------------------------------------------------------------------

WRAP = _comp("wrap", [_op("in1", "in"), _op("null1", "null")], [_wire("in1", "null1")])


@pytest.fixture
def two_outs(monkeypatch):
    monkeypatch.setattr(bridge, "_load_external_manifest", lambda path: {"manifest": {
        "wrapper": False, "inputs": [{"name": "in1", "op_type": "TOP:in"}],
        "outputs": [{"name": n, "op_type": "TOP:out"} for n in ("out1", "out2")]}})


@BOTH
@LEVELS
@pytest.mark.parametrize("target", ["wrap", "wrap/in1"])
def test_a_missing_out_op_of_a_loaded_component_stops_the_build(
        tmp_path, two_outs, mode, path, target):
    ops = [{"name": "ext", "external_tox": "two.tox"}, WRAP]
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path / "a", _at(path, ops, [_wire("ext/out7", target)]), mode)
    said = str(stopped.value)
    assert "no out op named 'out7'" in said and "['out1', 'out2']" in said
    advice, = re.findall(r'Use "from": "([^"]+)"', said)
    assert advice == "ext/out1"
    _, folder = _build(tmp_path / "b", _at(path, ops, [_wire(advice, target)]), mode)
    assert _rows(folder, "wrap", ".network") == ["0 ext/out1"]


@BOTH
def test_what_td_validate_promises_of_a_loaded_component_is_what_the_build_does(
        tmp_path, two_outs, mode):
    design = _at("", [{"name": "ext", "external_tox": "two.tox"}, WRAP],
                 [_wire("ext/out7", "wrap")])
    promise, = [w.message for w in ComponentSourceValidator().validate(_network(design)).warnings]
    assert "The build reads the .tox and stops with a clear error if a wire does not fit" in promise
    with pytest.raises(ValueError, match="no out op named 'out7'"):
        _build(tmp_path, design, mode)


@BOTH
@LEVELS
def test_an_out_op_that_is_there_is_written_as_before(tmp_path, two_outs, mode, path):
    _, folder = _build(tmp_path, _at(path, [{"name": "ext", "external_tox": "two.tox"}, WRAP],
                                     [_wire("ext/out2", "wrap")]), mode)
    assert _rows(folder, "wrap", ".network") == ["0 ext/out2"]


# --------------------------------------------------------------------------------------
# One wire in two lists
# --------------------------------------------------------------------------------------

SOURCES = [_op("noise1"), _op("ramp1", "ramp")]


def _composite(*inputs):
    return _op("comp1", "composite", inputs=list(inputs))


# the operator's own list, the wires of ``connections`` -> the rows, how many were given twice
IN_TWO_LISTS = {
    "both wires": (["noise1", "ramp1"], [("noise1", {}), ("ramp1", {})],
                   ["0 noise1", "1 ramp1"], 2),
    "one of them": (["noise1"], [("noise1", {}), ("ramp1", {})], ["0 noise1", "1 ramp1"], 1),
    "in another order": (["ramp1", "noise1"], [("noise1", {}), ("ramp1", {})],
                         ["0 ramp1", "1 noise1"], 2),
    "with the same numbers": (["noise1", "ramp1"],
                              [("ramp1", {"to_input": 1}), ("noise1", {"to_input": 0})],
                              ["0 noise1", "1 ramp1"], 2),
    "the number only in connections": ([{"src": "noise1"}, {"src": "ramp1"}],
                                       [("noise1", {"to_input": 1})],
                                       ["0 ramp1", "1 noise1"], 1),
    "with its output named": (["noise1"], [("noise1/out1", {})], ["0 noise1"], 1),
    "one source twice in one list": (["noise1", "ramp1", "noise1"],
                                     [("noise1", {}), ("ramp1", {})],
                                     ["0 noise1", "1 ramp1", "2 noise1"], 2),
    "twice in both lists": (["noise1", "noise1"], [("noise1", {}), ("noise1", {})],
                            ["0 noise1", "1 noise1"], 2),
    "twice in both, one with its number": (
        ["noise1", "noise1"], [("noise1", {}), ("noise1", {"to_input": 0})],
        ["0 noise1", "1 noise1"], 2),
}


@BOTH
@LEVELS
@pytest.mark.parametrize("case", list(IN_TWO_LISTS))
def test_a_wire_in_two_lists_is_built_once_and_both_tools_say_so(tmp_path, mode, path, case):
    inputs, conns, rows, twice = IN_TWO_LISTS[case]
    design = _at(path, SOURCES + [_composite(*inputs)],
                 [_wire(src, "comp1", **kw) for src, kw in conns])
    sentence, place, folder = _both_say(tmp_path, design, mode)
    assert _rows(folder, "comp1") == rows
    shown = f"{path}/comp1" if path else "comp1"
    assert sentence.startswith(f"'{shown}' has {twice} wire{'s' if twice > 1 else ''} given in "
                               f"more than one list (")
    assert '"connections"' in sentence and '"inputs"' in sentence
    assert "connections[" in place or "inputs[" in place


@BOTH
def test_the_number_of_wires_the_build_reports(tmp_path, mode):
    design = _at("", SOURCES + [_composite("noise1", "ramp1")],
                 [_wire("noise1", "comp1"), _wire("ramp1", "comp1")])
    assert _build(tmp_path, design, mode)[0].wires_written == 2


@BOTH
@LEVELS
def test_into_an_operator_with_one_input_it_was_refused_as_a_second_wire(tmp_path, mode, path):
    design = _at(path, [_op("noise1"), _op("null1", "null", inputs=["noise1"])],
                 [_wire("noise1", "null1")])
    _, _, folder = _both_say(tmp_path, design, mode)
    assert _rows(folder, "null1") == ["0 noise1"]


@BOTH
def test_a_wire_in_the_list_above_and_in_the_components_own(tmp_path, mode):
    box = _comp("box", SOURCES + [_op("comp1", "composite")], [_wire("noise1", "comp1"),
                                                             _wire("ramp1", "comp1")])
    design = {"operators": [box], "connections": [_wire("box/noise1", "box/comp1")]}
    sentence, _, folder = _both_say(tmp_path, design, mode)
    assert _rows(folder, "comp1") == ["0 noise1", "1 ramp1"]
    assert "the \"connections\" of 'box'" in sentence


@BOTH
def test_out_of_a_component_the_same_out_op_is_the_same_wire(tmp_path, mode):
    fx = _comp("fx", [_op("ramp1", "ramp"), _op("out1", "out")], [_wire("ramp1", "out1")])
    design = _at("", [fx, _composite("fx")], [_wire("fx/out1", "comp1")])
    _, _, folder = _both_say(tmp_path, design, mode)
    assert _rows(folder, "comp1") == ["0 fx/out1"]


@BOTH
@pytest.mark.parametrize("given, number", [("noise1", {}), ({"src": "noise1"}, {"to_input": 0})],
                         ids=["the list's is left out", "the operator's is left out"])
def test_in_the_parent_form_too(tmp_path, mode, given, number):
    """The operator stands in ``p``, and its ``inputs`` are read from there and from the top."""
    ops = [_op("p", "base", "COMP"), _op("noise1", parent="p"),
           dict(_composite(given), parent="p")]
    design = {"meta": {"mode": mode}, "operators": ops,
              "connections": [_wire("p/noise1", "p/comp1", **number)]}
    _, _, folder = _both_say(tmp_path, design, mode)
    assert _rows(folder, "comp1") == ["0 noise1"]
    assert len(_network(design).connections) == 1


@BOTH
@LEVELS
def test_each_advice_followed_does_what_it_says(tmp_path, mode, path):
    """'Give a wire in one list only', and 'to wire a source in twice, write it twice in that
    list': in either list."""
    design = _at(path, SOURCES + [_composite("noise1", "ramp1")], [_wire("noise1", "comp1")])
    sentence, _, _ = _both_say(tmp_path / "given", design, mode)
    assert sentence.endswith("Give a wire in one list only; to wire a source in twice, write "
                             "it twice in that list.")
    wired = [_wire("noise1", "comp1"), _wire("ramp1", "comp1")]
    for n, (inputs, conns, rows) in enumerate([
            (["noise1", "ramp1"], [], ["0 noise1", "1 ramp1"]),
            ([], wired, ["0 noise1", "1 ramp1"]),
            (["noise1", "ramp1", "noise1"], [], ["0 noise1", "1 ramp1", "2 noise1"]),
            ([], wired + wired[:1], ["0 noise1", "1 ramp1", "2 noise1"])]):
        design = _at(path, SOURCES + [_composite(*inputs)], conns)
        assert _said(design) == []
        builder, folder = _build(tmp_path / str(n), design, mode)
        assert _rows(folder, "comp1") == rows
        assert not [w for w in builder.build_warnings if "more than one list" in w]


@BOTH
@LEVELS
def test_two_wires_that_differ_stay_two(tmp_path, mode, path):
    """Another input, or another source: nothing is given twice."""
    design = _at(path, SOURCES + [_composite("noise1")],
                 [_wire("noise1", "comp1", to_input=2), _wire("ramp1", "comp1")])
    assert _said(design) == []
    _, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "comp1") == ["0 noise1", "1 ramp1", "2 noise1"]


# --------------------------------------------------------------------------------------
# One source twice in one list
# --------------------------------------------------------------------------------------

@BOTH
@LEVELS
def test_one_source_twice_in_one_list_is_two_wires_at_every_level(tmp_path, mode, path):
    design = _at(path, SOURCES + [_op("switch1", "switch"), _op("displace1", "displace")],
                 [_wire(s, "switch1") for s in ("noise1", "ramp1", "noise1")]
                 + [_wire("noise1", "displace1"), _wire("noise1", "displace1")])
    assert _said(design) == []
    builder, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "switch1") == ["0 noise1", "1 ramp1", "2 noise1"]
    assert _rows(folder, "displace1") == ["0 noise1", "1 noise1"]
    assert builder.wires_written == 5


@BOTH
def test_in_a_containers_entry_too(tmp_path, mode):
    design = {"operators": [], "connections": [], "containers": [{
        "name": "box", "operators": SOURCES + [_op("switch1", "switch")],
        "connections": [_wire(s, "switch1") for s in ("noise1", "ramp1", "noise1")]}]}
    _, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "switch1") == ["0 noise1", "1 ramp1", "2 noise1"]


# --------------------------------------------------------------------------------------
# A wire past the last input
# --------------------------------------------------------------------------------------

PAST = [_wire("noise1", "level1"), _wire("mask1", "level1")]


def _level(**kw):
    return [_op("noise1"), _op("mask1", "ramp"), _op("level1", "level", **kw)]


@pytest.mark.requires_kb
@BOTH
@LEVELS
@pytest.mark.parametrize("given", [
    {"parameters": {"opacity": {"expr": "op('mask1').width / 1920"}}},
    {"params": {"opacity": "op('mask1').width / 1920"}},
    {"parameters": {"Opacity": {"expr": "op('mask1').width / 1920"}}},
    {"expressions": {"opacity": "op('mask1').width / 1920"}},
], ids=["an object", "a text", "a capital", "expressions"])
def test_a_parameter_that_takes_no_operator_is_no_excuse(tmp_path, mode, path, given):
    _both_refuse(tmp_path, _at(path, _level(**given), PAST),
                 "that is an input it does not have", mode)


@pytest.mark.requires_kb
@BOTH
def test_the_wire_removed_as_the_sentence_says_the_design_is_built(tmp_path, mode):
    design = _at("", _level(parameters={"opacity": {"expr": "op('mask1').width / 1920"}}), PAST)
    with pytest.raises(DesignError, match="Remove the wire"):
        _network(design)
    _, folder = _build(tmp_path, _at("", design["operators"], PAST[:1]), mode)
    assert _rows(folder, "level1") == ["0 noise1"]
    parm, = folder.rglob("level1.parm")
    assert "op('mask1').width / 1920" in parm.read_text(encoding="utf-8")


@BOTH
@LEVELS
@pytest.mark.parametrize("params", [
    {"geometry": "ramp1"}, {"geometry": {"expr": "op('ramp1')"}}, {"Geometry": "ramp1"},
], ids=["a text", "an expression", "a capital"])
def test_a_parameter_that_takes_an_operator_still_is_one(tmp_path, mode, path, params):
    design = _at(path, [_op("ramp1", "ramp"), _op("render1", "render", parameters=params)],
                 [_wire("ramp1", "render1")])
    _network(design)
    _build(tmp_path, design, mode)


@pytest.mark.parametrize("why, record", [
    ("the KB has no such parameter", None), ("the KB gives it no type", {"type": None}),
    ("the KB calls it unknown", {"type": "unknown"}), ("it takes an operator", {"type": "op"})])
def test_the_kbs_silence_refuses_nothing(monkeypatch, why, record):
    """The KB lacks whole parameter pages of some operators."""
    found = record and menu_index.Found("Level TOP", "opacity", record, False)
    index = type("Index", (), {"find": lambda self, token, code: found})()
    monkeypatch.setattr(menu_index, "installed", lambda: index)
    _network(_at("", _level(parameters={"opacity": {"expr": "op('mask1').width"}}), PAST))
