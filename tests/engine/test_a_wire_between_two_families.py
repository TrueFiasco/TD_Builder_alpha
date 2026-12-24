"""Ticket 216: a wire between two families, a Noise TOP into a Math CHOP.

``td_validate`` refused it at the top level ("Cannot connect TOP to CHOP") and called it
valid inside a component; the build wrote it at both levels without a word. Both tools
refuse it now at every level, in one sentence with the wire's place, before a file is
written. The rule is one of the shared wire rules (``core/wires.py``, ``two_families``).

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

from core import design as reader  # noqa: E402
from core import input_limits, wires  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.logical_validator import LogicalValidator  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])
LEVELS = pytest.mark.parametrize("path", ["", "a", "x/a"], ids=["top", "one down", "two down"])


def _op(name, kind, family, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, ops, conns=()):
    return _op(name, "base", "COMP", operators=list(ops), connections=list(conns))


def _wire(src, dst):
    return {"from": src, "to": dst}


def _box(name, family):
    return _comp(name, [_op("in1", "in", family), _op("out1", "out", family)],
                 [_wire("in1", "out1")])


def _at(path, ops, conns=()):
    """The operators and wires at this path, "" for the top level."""
    ops, conns = copy.deepcopy(list(ops)), list(conns)
    for name in reversed([p for p in path.split("/") if p]):
        ops, conns = [_comp(name, ops, conns)], []
    return {"operators": ops, "connections": conns}


def _place(path, place):
    return f"/project1/{path}.{place}" if path else place


N, M = _op("n", "noise", "TOP"), _op("m", "math", "CHOP")
PALETTE = {"name": "pal", "palette": "made_up"}


def _made_up(node):
    """A registered component with a CHOP In op and a TOP Out op, as both tools read it."""
    return (["in1"], True, "made_up.tox", ["out1"], {"in1": "CHOP"}, {"out1": "TOP"}) \
        if node.get("palette") else None


def _found(design, **kw):
    """The wires the shared rules say join two families; nothing else is wrong with it.
    They are asked about the design as it is built: a node with a "parent" is inside it."""
    got = []
    assert wires.design_wire_problems(
        reader.read(design).network, _made_up, lambda node, scope=None: input_limits.limits_for_node(node, scope),
        misfits=got, **kw) == []
    return got


def _write(folder, design, mode):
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
    return folder


# name -> (operators, wires, the two families, the source and the target in the sentence)
TWO = {
    "between operators": (
        [N, M], [_wire("n", "m")], ("TOP", "CHOP"), "'{}n' (TOP)", "'{}m' (CHOP)"),
    "out of a component": (
        [_box("b", "TOP"), M], [_wire("b", "m")], ("TOP", "CHOP"),
        "'{}b' (Out op 'out1' is TOP)", "'{}m' (CHOP)"),
    "out of a component, the Out op named": (
        [_box("b", "TOP"), M], [_wire("b/out1", "m")], ("TOP", "CHOP"),
        "'{}b' (Out op 'out1' is TOP)", "'{}m' (CHOP)"),
    "into a component": (
        [N, _box("b", "CHOP")], [_wire("n", "b")], ("TOP", "CHOP"), "'{}n' (TOP)",
        "'{}b' (In op 'in1' is CHOP)"),
    "into a component, the In op named": (
        [N, _box("b", "CHOP")], [_wire("n", "b/in1")], ("TOP", "CHOP"), "'{}n' (TOP)",
        "'{}b' (In op 'in1' is CHOP)"),
    "into a component by number": (
        [N, _box("b", "CHOP")], [dict(_wire("n", "b"), to_input=0)], ("TOP", "CHOP"),
        "'{}n' (TOP)", "'{}b' (In op 'in1' is CHOP)"),
    "from a component into a component": (
        [_box("b", "SOP"), _box("c", "CHOP")], [_wire("b", "c")], ("SOP", "CHOP"),
        "'{}b' (Out op 'out1' is SOP)", "'{}c' (In op 'in1' is CHOP)"),
    "from a helper DAT": (
        [_op("g", "glsl", "TOP"), M], [_wire("g_pixel", "m")], ("DAT", "CHOP"),
        "'{}g_pixel' (DAT)", "'{}m' (CHOP)"),
    "into a conversion operator, another family": (
        [N, _op("m", "sopto", "CHOP")], [_wire("n", "m")], ("TOP", "CHOP"), "'{}n' (TOP)",
        "'{}m' (CHOP)"),
    "from a component with nothing in it": (
        [_op("g", "geo", "COMP"), _op("m", "null", "TOP")], [_wire("g", "m")], ("COMP", "TOP"),
        "'{}g' (COMP)", "'{}m' (TOP)"),
    "into a component with nothing in it": (
        [N, _op("m", "base", "COMP")], [_wire("n", "m")], ("TOP", "COMP"), "'{}n' (TOP)",
        "'{}m' (COMP)"),
    # td_validate let the next three pass; TouchDesigner 2025.33550 drops them
    "a material into a TOP": (
        [_op("p", "phong", "MAT"), _op("m", "null", "TOP")], [_wire("p", "m")], ("MAT", "TOP"),
        "'{}p' (MAT)", "'{}m' (TOP)"),
    "from a component with nothing in it into one with an In op": (
        [_op("g", "geo", "COMP"), _box("b", "TOP")], [_wire("g", "b")], ("COMP", "TOP"),
        "'{}g' (COMP)", "'{}b' (In op 'in1' is TOP)"),
    "from an Out op into a component with nothing in it": (
        [_box("b", "TOP"), _op("g", "geo", "COMP")], [_wire("b", "g")], ("TOP", "COMP"),
        "'{}b' (Out op 'out1' is TOP)", "'{}g' (COMP)"),
}
OF_A_PALETTE = {
    "out of a palette component": (
        [PALETTE, M], [_wire("pal", "m")], ("TOP", "CHOP"),
        "'{}pal' (Out op 'out1' is TOP)", "'{}m' (CHOP)"),
    "into a palette component": (
        [N, PALETTE], [_wire("n", "pal")], ("TOP", "CHOP"), "'{}n' (TOP)",
        "'{}pal' (In op 'in1' is CHOP)"),
}


def _design(name, path, inputs=False):
    ops, conns = {**TWO, **OF_A_PALETTE}[name][:2]
    if inputs:
        ops = [dict(o, inputs=[conns[0]["from"]]) if o["name"] == conns[0]["to"] else o
               for o in ops]
        conns = []
    return _at(path, ops, conns)


def _sentence(name, path):
    families, source, target = {**TWO, **OF_A_PALETTE}[name][2:]
    prefix = f"{path}/" if path else ""
    return wires.two_families((families[0], source.format(prefix)),
                              (families[1], target.format(prefix)))


@LEVELS
@pytest.mark.parametrize("name", list(TWO) + list(OF_A_PALETTE))
def test_it_is_found_at_every_level(name, path):
    found, = _found(_design(name, path), docked={
        f"{path}/g_pixel".lstrip("/"): "g"} if "helper" in name else {})
    assert found["sentence"] == _sentence(name, path)
    assert found["sentence"].startswith("Cannot connect {} to {}: ".format(*found["families"]))
    assert found["entry"] == (f"{path}.connections[0]" if path else "connections[0]")


@BOTH
@LEVELS
@pytest.mark.parametrize("name", list(TWO))
def test_the_build_refuses_it_before_a_file_is_written(tmp_path, name, path, mode):
    with pytest.raises(ValueError) as said:
        _write(tmp_path, _design(name, path), mode)
    place = _place(path, "connections[0]")
    assert str(said.value) == f"{_sentence(name, path)[:-1]} ({place})."
    assert not list(tmp_path.rglob("*.n"))


@pytest.mark.requires_kb
@LEVELS
@pytest.mark.parametrize("name,inputs", [
    pytest.param(n, i, id=f"{n}, {'inputs' if i else 'connections'}") for n in TWO
    for i in (False, True)      # a wire on the operator's own list names no In op
    if not (i and ("/" in TWO[n][1][0]["to"] or "to_input" in TWO[n][1][0]))])
def test_td_validate_says_the_same(name, inputs, path):
    network = FormatConverter().from_builder(_design(name, path, inputs))
    error, = LogicalValidator().validate(network).errors
    assert (error.message, error.code) == (_sentence(name, path), "INCOMPATIBLE_CONNECTION_TYPES")
    target = TWO[name][1][0]["to"]
    at = [o["name"] for o in TWO[name][0]].index(target.split("/")[0])
    assert error.location.replace("/project1", "").endswith(
        "connections[0]" if not inputs else f"{target}.inputs[0]" if path
        else f"operators[{at}].inputs[0]")


# ---------------------------------------------------------------------------
# What fits
# ---------------------------------------------------------------------------
FITS = {
    "one family": ([N, _op("t", "null", "TOP")], [_wire("n", "t")]),
    "a component's own ops": ([_box("b", "TOP")], []),
    "through components of one family": (
        [_box("b", "TOP"), _box("c", "TOP")], [_wire("b", "c")]),
    "a conversion operator's first wire": (
        [N, _op("m", "topto", "CHOP")], [_wire("n", "m")]),
    "a conversion operator behind a component": (
        [_box("b", "SOP"), _op("m", "sopto", "CHOP")], [_wire("b", "m")]),
    # a Geometry COMP into another is the parent wire, which TouchDesigner keeps
    "two components joined as COMPs": (
        [_op("g", "geo", "COMP"), _op("h", "geo", "COMP")], [_wire("g", "h")]),
    "a palette component of the family": (
        [_op("c", "constant", "CHOP"), PALETTE, _op("t", "null", "TOP")],
        [_wire("c", "pal"), _wire("pal", "t")]),
}


@LEVELS
@pytest.mark.parametrize("name", list(FITS))
def test_a_wire_that_fits_is_no_finding(name, path):
    assert _found(_at(path, *FITS[name])) == []


def test_a_conversion_operator_fed_from_above_reads_its_family():
    """The wire only sets the source parameter, so what counts is the source's family."""
    def design(source):
        return {"operators": [N, _op("s", "box", "SOP"), _comp(
            "a", [_op("m", "sopto", "CHOP")], [_wire(source, "m")])], "connections": []}
    assert _found(design("../s")) == []
    found, = _found(design("../n"))
    assert found["sentence"] == wires.two_families(("TOP", "'../n' (TOP)"),
                                                   ("CHOP", "'a/m' (CHOP)"))


def test_the_parent_form():
    ops = [_op("p", "base", "COMP"), dict(N, parent="p"), dict(_op("out1", "out", "TOP"), parent="p"),
           dict(M, parent="p"), _op("k", "math", "CHOP")]
    for wire, source in ((_wire("n", "m"), "'p/n' (TOP)"), (_wire("p/n", "p/m"), "'p/n' (TOP)"),
                         (_wire("p/out1", "k"), "'p' (Out op 'out1' is TOP)")):
        found, = _found({"operators": ops, "connections": [wire]})
        assert f"{source} feeds " in found["sentence"]


@pytest.mark.parametrize("optype,parameter", [
    # without the KB "datto" of the SOP family is not known
    pytest.param(*pair, id=pair[0], marks=[pytest.mark.requires_kb] * (pair[0] == "dattoSOP"))
    for pair in wires._READS_BY.items()])
def test_an_operator_made_for_both_families_is_told_its_parameter(optype, parameter):
    """A design an agent made: a Pattern CHOP named in "chop" of a CHOP to POP, and wired
    into it too. "Use an operator made for it" is no help there."""
    kind, family = re.fullmatch(r"([a-z]+to)([A-Z]+)", optype).groups()
    source, wire = kind[:-2].upper(), _wire("a", "c")
    ops = [_op("a", {"DAT": "table"}.get(source, "null"), source),
           _op("c", kind, family, parameters={parameter: "a"})]
    said, = _found({"operators": ops, "connections": [wire]})
    assert said["families"] == (source, family)
    assert f'reads its {source} from the "{parameter}" parameter' in said["sentence"]
    # ... and one it does not name yet: beyond the inputs, of which most of them have none
    del ops[1]["parameters"]
    got = []
    said = wires.design_wire_problems(
        {"operators": ops, "connections": [wire]}, None,
        lambda node, scope=None: input_limits.limits_for_node(node, scope), misfits=got)
    assert len(said + got) == 1 and f'the "{parameter}" parameter' in str(said + got)


@pytest.mark.requires_kb
@pytest.mark.parametrize("optype,parameter", wires._READS_BY.items(), ids=list(wires._READS_BY))
def test_that_parameter_is_one_the_operator_has(optype, parameter):
    operators = json.loads((_REPO_ROOT / "KB" / "operators.json").read_text(encoding="utf-8"))
    source, family = re.fullmatch(r"([a-z]+)to([A-Z]+)", optype).groups()
    params, = [o["parameters"] for o in operators["operators"]
               if o["name"] == f"{source.upper()} to {family}"]
    assert [p["type"] for p in params if p["code"] == parameter] == ["op"]


@BOTH
@pytest.mark.parametrize("target", ["c", "c/in1"])
@pytest.mark.parametrize("own,way", [
    ({"parameters": {"externaltox": "x.tox"}}, 'Give the file in the "external_tox" field'),
    ({"expressions": {"clone": "op('../master')"}}, "List its In and Out ops inside it")],
    ids=["externaltox", "clone"])
def test_a_component_a_parameter_fills_takes_no_wire_here(tmp_path, own, way, target, mode):
    """The build writes the wire onto the component itself, where TouchDesigner drops it
    (BUG-3). The "external_tox" field is the form whose In ops the build reads; a clone has
    no file to give there (ticket 236)."""
    design = {"operators": [N, _op("c", "base", "COMP", **own)], "connections": [_wire("n", target)]}
    said, = _found(design)
    assert said["families"] == ("TOP", "COMP") and way in said["sentence"]
    with pytest.raises(ValueError):
        _write(tmp_path, design, mode)
    assert not list(tmp_path.rglob("*.n"))


def test_one_name_in_two_parents_is_no_reason_to_refuse():
    """``a`` in ``p`` is a TOP, ``a`` in ``q`` a CHOP (ticket 217): both wires are right."""
    ops = [_op("p", "base", "COMP"), _op("q", "base", "COMP"),
           _op("a", "noise", "TOP", parent="p"), _op("t", "null", "TOP", parent="p"),
           _op("a", "noise", "CHOP", parent="q"), _op("m", "null", "CHOP", parent="q")]
    for order in (ops, ops[:2] + ops[4:] + ops[2:4]):
        assert _found({"operators": order, "connections": [
            _wire("p/a", "p/t"), _wire("q/a", "q/m")]}) == []


def test_of_one_name_in_two_parents_the_one_the_wire_means_is_judged():
    """The TOP ``a`` of ``p`` into a CHOP of ``p``: the CHOP ``a`` of ``q`` does not hide it."""
    ops = [_op("p", "base", "COMP"), _op("q", "base", "COMP"),
           _op("a", "noise", "TOP", parent="p"), _op("m", "null", "CHOP", parent="p"),
           _op("a", "noise", "CHOP", parent="q"), _op("m", "null", "TOP", parent="q")]
    for order in (ops, ops[:2] + ops[4:] + ops[2:4]):
        for ends, families in ((("p/a", "p/m"), "TOP to CHOP"), (("q/a", "q/m"), "CHOP to TOP")):
            said, = _found({"operators": order, "connections": [_wire(*ends)]})
            assert families in str(said), (ends, said)


@pytest.mark.parametrize("ops,wire", [
    ([_op("g1", "geo", "COMP"), _op("g2", "geo", "COMP")], ("g1", "g2")),
    ([_op("n1", "null", "COMP"), _op("g2", "geo", "COMP")], ("n1", "g2")),
], ids=["Geometry into Geometry", "Null into Geometry"])
def test_the_parent_wire_of_two_components_is_no_wire_between_families(ops, wire):
    """TouchDesigner 2025.33550 keeps it, on the connector at the component's top."""
    assert _found({"operators": ops, "connections": [_wire(*wire)]}) == []
    assert _found({"operators": [_op("a", "base", "COMP", operators=ops,
                                     connections=[_wire(*wire)])], "connections": []}) == []


@pytest.mark.requires_kb
def test_a_network_that_is_no_builder_design_is_judged_by_its_own_wires():
    report = LogicalValidator().validate({
        "operators": [{"path": "/project1/n", "family": "TOP", "type": "noise"},
                      {"path": "/project1/m", "family": "CHOP", "type": "math"}],
        "connections": [{"from": "/project1/n", "to": "/project1/m"}]})
    error, = report.errors
    assert error.message == wires.two_families(("TOP", "'/project1/n' (TOP)"),
                                               ("CHOP", "'/project1/m' (CHOP)"))
