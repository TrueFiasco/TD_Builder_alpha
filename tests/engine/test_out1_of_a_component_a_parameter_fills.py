"""Ticket 236: ``c/out1``, where ``c`` gets its content from a parameter.

``"noise1/out1"`` is ``noise1``: an ordinary operator has one set of connectors. The build
took ``/out1`` off the name of every node that lists nothing inside it, also of a component
whose ``externaltox`` or ``clone`` parameter fills it. ``c/out1`` and ``c/out2`` were both
written as ``c``, a component's own name, which gives TouchDesigner nothing, and both tools
called that right.

An output of such a component is written as given now, and both tools warn that nobody
checked it. A component that nothing fills has no outputs: ``c/out1`` is refused as ``c``
is. The rules are the shared ones of ``core/wires.py`` (``filled_by``, ``not_checked``).

KB-free but for the tests marked ``requires_kb``: td_validate reads the KB to judge a wire.
"""
import copy
import json
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

from core import design as reader, input_limits, wires  # noqa: E402
from core.component_registry import load_registry  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
LEVELS = pytest.mark.parametrize("path", ["", "w", "x/w"], ids=["top", "one down", "two down"])


@pytest.fixture(autouse=True)
def _names_without_the_kb(monkeypatch):
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, ops=(), conns=(), **kw):
    inside = {"operators": list(ops), "connections": list(conns)} if ops else {}
    return _op(name, "base", "COMP", **inside, **kw)


def _wire(src, dst):
    return {"from": src, "to": dst}


def _at(path, ops, conns=()):
    """The operators and wires at this path, "" for the top level."""
    ops, conns = copy.deepcopy(list(ops)), list(conns)
    for name in reversed([p for p in path.split("/") if p]):
        ops, conns = [_comp(name, ops, conns)], []
    return {"operators": ops, "connections": conns}


def _build(folder, design, mode):
    folder = Path(folder) / mode
    folder.mkdir(parents=True, exist_ok=True)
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
    """The wires written into an operator (into a component: ``.network``, where rows on the
    connector itself follow each)."""
    file, = folder.rglob(name + suffix)
    _, _, rest = file.read_text(encoding="utf-8").partition("inputs\n{\n")
    rows = [[part.strip() for part in row.split("\t")]
            for row in rest.partition("}")[0].splitlines()]
    return [row for row in rows if row[0].isdigit()]


def _problems(design, **kw):
    """The shared rules as both tools ask them, what names nothing or does not fit last."""
    missing, misfits = [], []
    said = wires.design_wire_problems(
        reader.read(copy.deepcopy(design)).network, None,
        lambda node, scope=None: input_limits.limits_for_node(node, scope),
        missing=missing, docked={}, misfits=misfits, **kw)
    return said + [m["sentence"] for m in missing + misfits]


def _warned(design):
    """The warnings of td_validate's component stage: (code, sentence, location)."""
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    assert not network.missing_ends and not network.two_family_wires
    report = ComponentSourceValidator().validate(network)
    assert not report.errors
    return [(w.code, w.message, w.location) for w in report.warnings]


def _both_refuse(tmp_path, design, words):
    """Both tools stop with one sentence, the build before a file is written."""
    with pytest.raises(DesignError) as said:
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    assert len(said.value.problems) == 1 and words in said.value.problems[0]
    for mode in ("toe", "tox"):
        with pytest.raises(ValueError) as stopped:
            _build(tmp_path, design, mode)
        assert str(stopped.value) == said.value.problems[0]
    assert not list(tmp_path.rglob("*.n"))


MASTER = _comp("k", [_op("a"), _op("b", "ramp"), _op("out1", "out"), _op("out2", "out")],
               [_wire("a", "out1"), _wire("b", "out2")])
# What fills the component -> (the parameter the warning names, the component itself).
FILLED = {
    "externaltox": ("externaltox", _comp("c", parameters={"externaltox": "x.tox"})),
    "externaltox under params": ("externaltox", _comp("c", params={"ExternalTox": "x.tox"})),
    "clone": ("clone", _comp("c", parameters={"clone": "k"})),
    "clone, an expression": ("clone", _comp("c", expressions={"clone": "op('k')"})),
    "the file of an Engine COMP": ("file", _op("c", "engine", "COMP",
                                               parameters={"file": "x.tox"})),
}
NOT_FILLED = {
    "Base COMP": _comp("c"),
    "Camera COMP": _op("c", "cam", "COMP"),
    "an empty clone": _comp("c", parameters={"clone": ""}),
    "an empty externaltox": _comp("c", parameters={"externaltox": {"value": ""}}),
    "an externaltox that is not loaded": _comp(
        "c", parameters={"externaltox": "x.tox", "enableexternaltox": False}),
    "a file parameter that fills nothing": _comp("c", parameters={"file": "x.tox"}),
    "an Engine COMP without a file": _op("c", "engine", "COMP"),
}


# --------------------------------------------------------------------------------------
# A component something else fills
# --------------------------------------------------------------------------------------

@LEVELS
@BOTH
@pytest.mark.parametrize("source", ["c/out1", "c/out2", "c/out", "c/picOut"])
@pytest.mark.parametrize("how", list(FILLED))
def test_its_output_is_written_as_given(tmp_path, how, source, mode, path):
    by, comp = FILLED[how]
    design = _at(path, [MASTER, comp, _op("d", "null", inputs=[source])])
    b, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "d") == [["0", source]]
    said, = [w for w in b.build_warnings if "not checked" in w]
    shown = f"{path}/c" if path else "c"
    assert said.startswith(f"'{shown}' ") and f'"{by}" parameter' in said and source in said
    # ... and td_validate says it in the same words, at the component's place
    assert _warned(design) == [("COMPONENT_NOT_CHECKED", said,
                                f"/project1/{shown}" if path else "c")]


@LEVELS
@BOTH
def test_two_outputs_are_two_sources(tmp_path, mode, path):
    """Both were ``c``: two wires from one place, whatever TouchDesigner makes of it."""
    comp, m = FILLED["externaltox"][1], _op("m", "composite")
    as_wires = _at(path, [comp, m], [_wire("c/out1", "m"), _wire("c/out2", "m")])
    as_inputs = _at(path, [comp, _op("m", "composite", inputs=["c/out1", "c/out2"])])
    for i, design in enumerate((as_wires, as_inputs)):
        b, folder = _build(tmp_path / str(i), design, mode)
        assert _rows(folder, "m") == [["0", "c/out1"], ["1", "c/out2"]]
        said, = [w for w in b.build_warnings if "not checked" in w]     # one for the component
        assert "2 wire(s)" in said and [w for _, w, _ in _warned(design)] == [said]


@BOTH
def test_into_the_in_op_of_a_component(tmp_path, mode):
    comp, box = FILLED["clone"][1], _comp("b", [_op("in1", "in"), _op("in2", "in")])
    design = _at("", [MASTER, comp, box], [_wire("c/out1", "b/in1"), _wire("c/out2", "b/in2")])
    _, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "b", ".network") == [["0", "c/out1"], ["1", "c/out2"]]
    # two outputs of one component are two wires on one In op, as from any component
    for source in ("c/out1", "c/out2"):
        said, = _problems(_at("", [MASTER, comp, box], [
            _wire("c/out1", "b/in1"), _wire(source, "b/in1")]))
        assert "In op 'in1'" in said


@BOTH
@pytest.mark.parametrize("source,path", [("c/out1", ""), ("c/out1", "w"), ("../c/out1", None),
                                         ("../c/picOut", None)])
def test_a_conversion_operator_reads_the_out_op(tmp_path, source, path, mode):
    """Its first wire sets its source parameter; ``op('c')`` would read the component."""
    comp, s = FILLED["externaltox"][1], _op("s", "sopto", "CHOP", inputs=[source])
    design = _at("", [comp, _comp("w", [s])]) if path is None else _at(path, [comp, s])
    assert _problems(design) == []
    b, folder = _build(tmp_path, design, mode)
    parm, = folder.rglob("s.parm")
    assert f"op('{source}')" in parm.read_text(encoding="utf-8")
    assert [w for _, w, _ in _warned(design)] == [
        w for w in b.build_warnings if "not checked" in w] != []


@pytest.mark.parametrize("family,kind", [
    ("CHOP", "topto"), ("CHOP", "sopto"), ("CHOP", "datto"), ("TOP", "chopto"),
    ("SOP", "chopto"), ("DAT", "chopto"), ("DAT", "sopto")])
def test_every_conversion_operator_takes_it(family, kind):
    """Of an output nobody can see the family is not known: no reason to refuse the wire."""
    s = _op("s", kind, family, inputs=["c/out1"])
    for design in (_at("", [FILLED["clone"][1], s]), _at("", [FILLED["clone"][1], _comp(
            "w", [dict(s, inputs=["../c/out1"])])])):
        assert _problems(design) == []


def test_the_parent_form_of_a_tox(tmp_path):
    own = {"parent": "p"}
    design = {"operators": [_op("c", "base", "COMP", parameters={"externaltox": "x.tox"}, **own),
                            _op("d", "null", **own)], "connections": [_wire("p/c/out2", "p/d")]}
    b, folder = _build(tmp_path, design, "tox")
    assert _rows(folder, "d") == [["0", "c/out2"]]
    assert [w for w in b.build_warnings if "not checked" in w] == [w for _, w, _ in _warned(design)]


# One name in two places of the "parent" form of a .tox: what ``c`` is, and the outputs it has.
TWO_PLACES = pytest.mark.parametrize("here,there", [("p", "q"), ("p", None), (None, "p")],
                                     ids=["two parents", "a parent", "the top level"])
KINDS = {"plain": _op("c"), "filled": FILLED["externaltox"][1], "clone": FILLED["clone"][1],
         "empty": _comp("c")}
ORDERS = pytest.mark.parametrize("first", [True, False], ids=["listed first", "listed last"])
SPELLINGS = pytest.mark.parametrize("form", ["inputs", "connections"])


def _beside_another(kind, other, here, there, first, form, source):
    """``c`` with a wire to ``d``, both in ``here``, and another ``c`` in ``there``."""
    def put(node, place):
        return {**copy.deepcopy(node), **({"parent": place} if place else {})}
    both = [put(KINDS[kind], here), put(KINDS[other], there)]
    at = f"{here}/" if here else ""
    d = put(_op("d", "null", **({"inputs": [source]} if form == "inputs" else {})), here)
    return {"operators": [_comp("p"), _comp("q"), d, *(both if first else both[::-1])],
            "connections": [] if form == "inputs" else [_wire(f"{at}{source}", f"{at}d")]}


@TWO_PLACES
@ORDERS
@SPELLINGS
@pytest.mark.parametrize("kind,other,source,written", [
    ("plain", "filled", "c/out1", "c"), ("plain", "clone", "c/out1", "c"),
    ("filled", "plain", "c/out1", "c/out1"), ("filled", "plain", "c/picOut", "c/picOut"),
    ("clone", "plain", "c/out2", "c/out2"), ("filled", "empty", "c/out2", "c/out2"),
    ("filled", "empty", "c/picOut", "c/picOut")])
def test_the_component_beside_the_wire_decides(tmp_path, kind, other, source, written, here,
                                               there, first, form):
    """The build asked by the name alone, and the operator listed last won: a Noise TOP's
    ``c/out1`` was written as an output it does not have, or a filled component's as ``c``."""
    design = _beside_another(kind, other, here, there, first, form, source)
    assert _problems(design) == []
    b, folder = _build(tmp_path, design, "tox")
    assert _rows(folder, "d") == [["0", written]]
    said = [w for w in b.build_warnings if "not checked" in w]
    assert len(said) == (kind != "plain") and [w for _, w, _ in _warned(design)] == said


@TWO_PLACES
@ORDERS
@SPELLINGS
@pytest.mark.parametrize("kind,source,words", [
    ("plain", "c/picOut", "names no operator"), ("empty", "c/picOut", "names no operator"),
    ("empty", "c/out1", "contains no Out operators")])
def test_nor_does_another_component_lend_it_outputs(tmp_path, kind, source, words, here, there,
                                                    first, form):
    design = _beside_another(kind, "filled", here, there, first, form, source)
    said, = _problems(design)
    assert words in said
    with pytest.raises(ValueError, match=words):
        _build(tmp_path, design, "tox")
    assert not list(tmp_path.rglob("*.n"))


FULL = {"operators": [_op("n1", "noise"), _op("out1", "out", inputs=["n1"])]}
BESIDE = pytest.mark.parametrize("other", ["plain", "filled", "clone", "empty"])


@TWO_PLACES
@ORDERS
@SPELLINGS
@BESIDE
@pytest.mark.parametrize("source", ["c/out1", "c"])
def test_a_component_that_lists_its_out_op_beside_another(tmp_path, source, other, here, there,
                                                          first, form):
    """The operator of that name listed first was asked: when it lists nothing, this one was
    told to add the Out op it has."""
    design = _beside_another("empty", other, here, there, first, form, source)
    design["operators"][3 if first else 4].update(copy.deepcopy(FULL))
    assert _problems(design) == []
    assert {code for code, _, _ in _warned(design)} <= {"COMPONENT_AS_SOURCE"}   # a note
    _, folder = _build(tmp_path, design, "tox")
    assert _rows(folder, "d") == [["0", "c/out1"]]


@ORDERS
@BESIDE
@pytest.mark.parametrize("source,out,words", [
    ("c/out9", "out", "only through one of its Out ops. 'p/c' Out ops: ['out1']"),
    ("c/n1", "out", "only through one of its Out ops. 'p/c' Out ops: ['out1']"),
    ("c", "null", "'p/c' contains no Out operators")])
def test_what_is_wrong_with_it_is_said_of_it(tmp_path, source, out, words, other, first):
    design = _beside_another("empty", other, "p", "q", first, "connections", source)
    ops = copy.deepcopy(FULL)
    ops["operators"][1]["type"] = out
    design["operators"][3 if first else 4].update(ops)
    said, = _problems(design)
    assert words in said
    with pytest.raises(ValueError, match=re.escape(words)):
        _build(tmp_path, design, "tox")


@ORDERS
@BESIDE
def test_it_is_not_wired_into_a_component_a_parameter_fills(tmp_path, other, first):
    """Its family is known, and the In ops there are not: refused in either order."""
    design = _beside_another("empty", other, "p", "q", first, "connections", "c/out1")
    design["operators"][3 if first else 4].update(copy.deepcopy(FULL))
    design["operators"][2] = {**_comp("d", parameters={"externaltox": "x.tox"}), "parent": "p"}
    said, = _problems(design)
    assert said.startswith("Cannot connect TOP to COMP: 'p/c' (Out op 'out1' is TOP) feeds 'p/d'")


@ORDERS
@pytest.mark.parametrize("kind,other,read", [("filled", "plain", "c/out1"),
                                             ("plain", "filled", "c")])
def test_a_conversion_operator_beside_another_component(tmp_path, kind, other, read, first):
    design = _beside_another(kind, other, "p", "q", first, "inputs", "c/out1")
    design["operators"][2].update(type="topto", family="CHOP")
    _, folder = _build(tmp_path, design, "tox")
    parm, = folder.rglob("d.parm")
    assert f"op('{read}')" in parm.read_text(encoding="utf-8")


@LEVELS
@BOTH
@pytest.mark.parametrize("into", ["d", "d/in1"])
@pytest.mark.parametrize("target", [_comp("c"), _op("c", "geo", "COMP")],
                         ids=["empty", "an empty Geometry COMP"])
def test_into_a_component_that_lists_no_in_op(tmp_path, target, into, mode, path):
    """Refused as from any other Out op, whose family is known: nothing fills it, so it has
    no In op, however that is said."""
    comp, d = FILLED["externaltox"][1], {**copy.deepcopy(target), "name": "d"}
    design = _at(path, [MASTER, comp, d], [_wire("c/out1", into)])
    said, = _problems(design)
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path, design, mode)
    without_place = [re.sub(r" \([^()]*\)\.$", ".", text) for text in (str(stopped.value), said)]
    assert without_place[0] == without_place[1] and not list(tmp_path.rglob("*.n"))


HOWS = ["externaltox", "clone", "the file of an Engine COMP"]


@LEVELS
@BOTH
@pytest.mark.parametrize("into", ["d", "d/in1"])
@pytest.mark.parametrize("source, target", [
    (s, t) for s in HOWS for t in HOWS if s != t or s == HOWS[2]], ids="-".join)
def test_from_one_filled_component_into_another(tmp_path, source, target, into, mode, path):
    """Nobody knows the ends: written as given, and one warning names what fills each. Where
    one parameter fills both, TouchDesigner drops it, and both tools refuse it (ticket 299,
    test_a_wire_between_two_filled_components.py)."""
    (by, comp), (fills, d) = FILLED[source], copy.deepcopy(FILLED[target])
    design = _at(path, [MASTER, comp, dict(d, name="d")], [_wire("c/out1", into)])
    assert _problems(design) == []
    b, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "d") == [["0", "c/out1"]]
    (code, said, place), = _warned(design)
    assert code == "COMPONENT_NOT_CHECKED" and place.endswith("connections[0].to")
    assert b.build_warnings == [f"{said[:-1]} ({place})."]
    at = f"{path}/" if path else ""
    assert (f'the "{by}" parameter fills both \'{at}c\' and \'{at}d\' when' if by == fills else
            f'the "{by}" parameter fills \'{at}c\' and the "{fills}" parameter \'{at}d\' when') in said
    ways = {"field": '"external_tox" field' in said, "inside": "inside" in said}
    assert ways == {"field": "externaltox" in (by, fills), "inside": {by, fills} != {"externaltox"}}


@BOTH
def test_the_external_tox_field_is_as_it_was(tmp_path, mode):
    """The build reads that file itself, so the warning is td_validate's alone. Here it finds
    none, and that is all it says (ticket 267)."""
    design = _at("", [_comp("c", external_tox="x.tox"), _op("d", "null", inputs=["c/out1"])])
    b, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "d") == [["0", "c/out1"]]
    said, = b.build_warnings
    assert said.startswith("external_tox component 'c': its .tox was not found"), said
    assert [code for code, _, _ in _warned(design)] == ["EXTERNAL_TOX_NOT_CHECKED"]


def test_no_wire_no_word():
    """A filled component nobody wires is no finding, nor one only wired by a wrong wire."""
    assert _warned(_at("", [FILLED["externaltox"][1], _op("d", "null")])) == []


def _said_and_warned(design):
    """What td_validate refuses of the wires, and what it says of those nobody checked."""
    network = FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    return ([m["sentence"] for m in network.missing_ends + network.two_family_wires],
            [u["sentence"] for u in network.unchecked_sources])


@LEVELS
@pytest.mark.parametrize("wire, words", [
    (("c/out1", "d"), "Cannot connect an Out op to COMP"),
    (("c/out1", "zz"), "names no operator"), (("c/out1", "e/x"), "names no operator")],
    ids=["into an empty component", "to a name that is not there", "to nothing in a TOP"])
def test_a_refused_wire_is_not_called_written(wire, words, path):
    """The refusal stood beside "The build writes them as given". Written twice or not, the
    wire is only refused; another out of the same component is still not checked."""
    ops = [FILLED["externaltox"][1], _comp("d"), _op("e", "null")]
    for times in (1, 2):
        (said,), warned = _said_and_warned(_at(path, ops, [_wire(*wire)] * times))
        assert words in said and warned == []
        (_,), (still,) = _said_and_warned(_at(
            path, ops, [_wire(*wire)] * times + [_wire("c/out2", "e")]))
        assert "1 wire(s) were not checked: 'c/out2' -> 'e'." in still


def test_a_wire_written_alike_in_another_component_is_still_named():
    """One of the two is refused; the other is only not checked, and reads the same."""
    inside = [FILLED["clone"][1], _comp("d", [_op("in1", "in")])], [_wire("c/out1", "d")]
    empty = [FILLED["clone"][1], _comp("d")], inside[1]
    (said,), (warned,) = _said_and_warned(
        {"operators": [MASTER, _comp("v", *empty), _comp("w", *inside)]})
    assert "'v/d'" in said and warned.startswith("'w/c' gets") and "'c/out1' -> 'd'" in warned


# --------------------------------------------------------------------------------------
# A component nothing fills
# --------------------------------------------------------------------------------------

@LEVELS
@pytest.mark.parametrize("source", ["c/out1", "c/out9", "c/output"])
@pytest.mark.parametrize("name", list(NOT_FILLED))
def test_an_empty_component_has_no_outputs(tmp_path, name, source, path):
    design = _at(path, [NOT_FILLED[name], _op("d", "null", inputs=[source])])
    shown = f"{path}/c" if path else "c"
    _both_refuse(tmp_path, design, f"Cannot wire 'd' from component '{shown}': a component is "
                                   f"never itself a data source, and '{shown}' contains no Out "
                                   f"operators.")


@LEVELS
@BOTH
@pytest.mark.parametrize("name", list(NOT_FILLED))
def test_nor_is_it_a_source_itself(tmp_path, name, path, mode):
    """Refused by both tools since ticket 216, and a name that is no output since 153."""
    for source, words in (("c", "Cannot connect COMP to TOP"), ("c/a", "names no operator")):
        design = _at(path, [NOT_FILLED[name], _op("d", "null", inputs=[source])])
        said, = _problems(design)
        assert words in said
        with pytest.raises(ValueError, match=words):
            _build(tmp_path, design, mode)
    assert not list(tmp_path.rglob("*.n"))


@pytest.mark.parametrize("target", [
    _comp("d", [_op("in1", "in")]), _op("d", "sopto", "CHOP"), _op("d", "render")],
    ids=["a component", "a conversion operator", "an operator without inputs"])
def test_whatever_it_is_wired_into(target):
    said = _problems(_at("", [_comp("c"), target], [_wire("c/out1", "d")]))
    assert "'c' contains no Out operators" in said[0]


# --------------------------------------------------------------------------------------
# The advice in a refusal, followed word for word
# --------------------------------------------------------------------------------------

def _refusal(design):
    """The one sentence td_validate and the build say."""
    with pytest.raises(DesignError) as said:
        FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    sentence, = said.value.problems
    return sentence


def _json_in(sentence, start):
    return json.JSONDecoder().raw_decode(sentence, sentence.index(start))[0]


@BOTH
@LEVELS
@pytest.mark.parametrize("source", ["speed", "speed/out1"])
@pytest.mark.parametrize("kind,family", [("slider", "CHOP"), ("button", "CHOP"), ("field", "DAT")])
def test_the_widget_for_a_gadget_touchdesigner_fills(tmp_path, kind, family, source, path, mode):
    """A built Slider COMP is empty, one made in TouchDesigner is not. "Add an Out op" was
    valid and SUCCESS, and carried nothing."""
    def design(node, wired):
        return _at(path, [node, _op("d", "null", family, inputs=[wired])])
    gadget = design(_op("speed", kind, "COMP"), source)
    said = _refusal(gadget)
    assert f"fills a {kind.capitalize()} COMP itself" in said
    with pytest.raises(ValueError) as stopped:
        _build(tmp_path / "gadget", gadget, mode)
    assert str(stopped.value) == said

    node, wired = _json_in(said, '{"name"'), _json_in(said[said.index('"from": '):], '"speed/')
    followed = design(node, wired)
    assert _problems(followed) == [] and _warned(followed) == []
    _, folder = _build(tmp_path / "followed", followed, mode)
    assert _rows(folder, "d") == [["0", "speed/valueOut"]]
    # ... and the output is there: the component is the palette's, with that Out op
    spec = load_registry()["components"][node["palette"]]
    assert {(o["out_op"], o["family"]) for o in spec["outputs"]} == {("valueOut", family)}
    parm, = folder.rglob("speed.parm")
    assert f"{node['palette']}.tox" in parm.read_text(encoding="utf-8")


@BOTH
@pytest.mark.parametrize("source", ["c", "c/out1"])
@pytest.mark.parametrize("kind", ["table", "animation", "time"])
def test_the_inside_of_a_component_touchdesigner_fills(tmp_path, kind, source, mode):
    """No widget of the palette does the same: the inside is listed. (``tableCOMP``: without
    the KB the type ``table`` is the DAT, whatever family is given.)"""
    d = _op("d", "null", "CHOP", inputs=[source])
    said = _refusal(_at("", [_op("c", f"{kind}COMP", "COMP"), d]))
    assert f"fills a{'n' * (kind == 'animation')} {kind.capitalize()} COMP itself" in said
    ops, wired = _json_in(said, '[{"name"'), _json_in(said[said.index('"from": '):], '"c/')
    followed = _at("", [_op("c", f"{kind}COMP", "COMP", operators=ops), dict(d, inputs=[wired])])
    assert _problems(followed) == [] and _warned(followed) == []
    _, folder = _build(tmp_path, followed, mode)
    assert _rows(folder, "d") == [["0", wired]]
    out = wired.partition("/")[2]
    source, = _rows(folder, out)        # the Out op has a wire, from an operator that is there
    assert (next(folder.rglob(f"{out}.n")).parent / f"{source[1]}.n").exists()


@BOTH
@LEVELS
@pytest.mark.parametrize("how", ["clone", "the file of an Engine COMP"])
def test_the_in_op_of_a_component_a_parameter_fills(tmp_path, how, path, mode):
    """A wire into one was refused with a pointer to the "external_tox" field, which neither
    has. TouchDesigner's own files hold the In and Out ops inside such a component."""
    by, comp = FILLED[how]
    n = _op("n")
    said, = _problems(_at(path, [MASTER, comp, n], [_wire("n", "c")]))
    assert f'its "{by}" parameter' in said and "external_tox" not in said
    listed = dict(comp, operators=[_json_in(said, '{"name"'), _op("out1", "out")])
    wired = _json_in(said[said.index("wire to "):], '"c/')
    followed = _at(path, [MASTER, listed, n, _op("d", "null", inputs=["c/out1"])],
                   [_wire("n", wired)])
    assert _problems(followed) == [] and _warned(followed) == []
    _, folder = _build(tmp_path, followed, mode)
    assert _rows(folder, "c", ".network") == [["0", "n"]]
    assert _rows(folder, "d") == [["0", "c/out1"]]
    parm, = folder.rglob("c.parm")      # the parameter still fills it
    assert any(line.startswith(f"{by} ") for line in parm.read_text(encoding="utf-8").splitlines())


@BOTH
@LEVELS
@pytest.mark.parametrize("wire", [("c", "d"), ("c/out1", "d"), ("c/out1", "d/in1")],
                         ids=["bare", "out", "out and in"])
def test_two_clones_that_list_their_ends_are_checked(tmp_path, wire, path, mode):
    """The warning sent both to the "external_tox" field, which a clone cannot use. For a wire
    of data it is a refusal since ticket 299, and the ops of the target are enough."""
    clones = [dict(copy.deepcopy(FILLED["clone"][1]), name=name) for name in "cd"]
    asked, at = _at(path, [MASTER, *clones], [_wire(*wire)]), f"{path}/" if path else ""
    if wire == ("c", "d"):
        (_, said, _), = _warned(asked)
        assert said.endswith(f"list the In and Out ops of '{at}c' and '{at}d' inside them as "
                             f"well, under the names they have there.")
    else:
        said = _refusal(asked)
        assert (f"list the In and Out ops of '{at}d' inside it as well, under the names they "
                f"have there. ") in said and "external_tox" not in said
    followed = [dict(node, operators=[_op("in1", "in"), _op("out1", "out")]) for node in clones]
    design = _at(path, [MASTER, *followed], [_wire(*wire)])
    assert _problems(design) == []
    assert "COMPONENT_NOT_CHECKED" not in [code for code, _, _ in _warned(design)]
    _, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "d", ".network") == [["0", "c/out1"]]


@BOTH
@pytest.mark.parametrize("how", ["clone", "externaltox"])
@pytest.mark.parametrize("end", ["the source", "the target"])
def test_the_parent_wire_names_what_fills_the_other_end(tmp_path, how, end, mode):
    """An object with an In or Out op that stays without a wire, beside one a parameter fills."""
    by, comp = FILLED[how]
    kind, name = ("in", "d") if end == "the source" else ("out", "e")
    other = _op(name, "geo", "COMP", operators=[_op(f"{kind}1", kind, "SOP")])
    wire = _wire("c", "d") if end == "the source" else _wire("e", "c")
    design = _at("", [MASTER, dict(comp, type="geo"), other], [wire])
    (_, said, _), = _warned(design)
    assert f'its "{by}" parameter fills it when TouchDesigner loads the file' in said
    assert ("give the file of 'c' in the \"external_tox\" field instead: the build reads the In "
            "and Out ops." if by == "externaltox" else
            "list the In and Out ops of 'c' inside it as well, under the names they have there."
            ) in said
    b, _ = _build(tmp_path, design, mode)
    assert [w for w in b.build_warnings if "parent wire" in w] == [
        f"{said[:-1]} (connections[0].to)."]


@LEVELS
@pytest.mark.parametrize("target,into", [
    (_comp("b", [_op("in1", "in", "CHOP")]), "b"), (_comp("b", [_op("in1", "in", "CHOP")]), "b/in1"),
    (_comp("b", parameters={"externaltox": "x.tox"}), "b"), (_comp("b"), "b")],
    ids=["an In op", "its In op", "a filled one", "an empty one"])
@pytest.mark.parametrize("source", ["speed", "speed/out1"])
@pytest.mark.parametrize("kind", ["slider", "animation"])
def test_a_gadget_wired_into_a_component(tmp_path, kind, source, target, into, path):
    """The rule for two components was asked first and said "Add an Out op inside 'speed'"."""
    design = _at(path, [_op("speed", kind, "COMP"), target], [_wire(source, into)])
    _both_refuse(tmp_path, design, "An Out op added alone would carry nothing. " + (
        "Use the palette's widget instead" if kind == "slider" else "List what makes its data"))
    assert "Add an Out op" not in _refusal(design)
    if kind == "slider" and target.get("operators"):
        node, wired = (_json_in(_refusal(design), start) for start in ('{"name"', '"speed/'))
        followed = _at(path, [node, target], [_wire(wired, into)])
        assert _problems(followed) == [] and _warned(followed) == []
        _, folder = _build(tmp_path, followed, "toe")
        assert _rows(folder, "b", ".network") == [["0", "speed/valueOut"]]


def test_the_file_of_a_component_goes_into_the_field():
    said, = _problems(_at("", [FILLED["externaltox"][1], _op("n")], [_wire("n", "c")]))
    assert 'its "externaltox" parameter' in said and '"external_tox" field' in said


# --------------------------------------------------------------------------------------
# What stays as it was
# --------------------------------------------------------------------------------------

@LEVELS
@BOTH
@pytest.mark.parametrize("source", ["n", "n/out1", "n/output"])
def test_an_ordinary_operator_is_its_own_source(tmp_path, source, mode, path):
    design = _at(path, [_op("n"), _op("d", "null", inputs=[source])])
    b, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "d") == [["0", "n"]]
    assert not b.build_warnings and _warned(design) == []


@BOTH
def test_the_parent_wire_of_two_components_is_left_alone(tmp_path, mode):
    """A Geometry COMP under another one: that wire is the component's own (ticket 231)."""
    design = _at("w", [_op("g", "geo", "COMP"), _op("h", "geo", "COMP")], [_wire("g", "h")])
    assert _problems(design) == []
    _, folder = _build(tmp_path, design, mode)
    assert _rows(folder, "h") == [["0", "g"]]


# --------------------------------------------------------------------------------------
# The rule itself, and the tools
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", list(FILLED))
def test_filled_by_names_the_parameter(how):
    by, comp = FILLED[how]
    assert wires.filled_by(comp) == by and wires.filled_elsewhere(comp)


@pytest.mark.parametrize("name", list(NOT_FILLED))
def test_filled_by_nothing(name):
    assert wires.filled_by(NOT_FILLED[name]) is None and not wires.filled_elsewhere(NOT_FILLED[name])


def test_parameters_that_cannot_be_read_are_not_called_empty():
    """The build names what is wrong with them; whether anything fills ``c`` is not known."""
    comp = _comp("c", parameters=["externaltox", "x.tox"])
    for source in ("c/out1", "c/picOut"):
        assert _problems(_at("", [comp, _op("d", "null", inputs=[source])])) == []


def test_only_a_component_is_filled():
    assert wires.filled_by(_op("n", parameters={"clone": "k", "file": "x.tox"})) is None


def test_filled_by_an_expression_listed_apart():
    comp = _comp("c")
    design = {**_at("", []), "operators": [MASTER, comp, _op("d", "null", inputs=["c/out2"])],
              "expressions": [{"operator": "c", "param": "clone", "expression": "op('k')"}]}
    assert wires.filled_by(comp, {"clone": "op('k')"}) == "clone"
    assert _problems(design) == []


@pytest.mark.requires_kb
@LEVELS
@pytest.mark.parametrize("comp,valid", [(FILLED["externaltox"][1], True), (_comp("c"), False)],
                         ids=["filled", "empty"])
def test_td_validate_says_it(comp, valid, path):
    from validation.pipeline import ValidationPipeline
    design = _at(path, [comp, _op("d", "null", inputs=["c/out1"])])
    if not valid:
        with pytest.raises(DesignError, match="contains no Out operators"):
            FormatConverter().from_builder(design)
        return
    report = ValidationPipeline().validate(FormatConverter().from_builder(design))
    found = [w for stage in report.stages for w in stage.warnings]
    assert report.valid and [w.code for w in found].count("COMPONENT_NOT_CHECKED") == 1
