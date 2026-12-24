"""Ticket 204: a wire with an end above the list that holds it, ``{"from": "../n", "to": "t"}``.

``td_validate`` called it valid and the build wrote ``0 ../n`` with SUCCESS; TouchDesigner
2025.33550 drops the wire on opening ("Not enough sources specified"), because a wire joins
operators of one component. Both tools refuse it now, in one sentence, before a file is
written.

Two kinds stay:
  * ``../a/n`` inside ``a`` is ``n``: the build writes the name alone;
  * the first wire of a conversion operator only sets its source parameter, which may name
    any operator: ``op('../b')``.

KB-free but for the tests marked ``requires_kb``: td_validate reads the KB to judge a wire.
"""
import copy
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
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name, kind="noise", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, ops, conns=()):
    return _op(name, "base", "COMP", operators=list(ops), connections=list(conns))


def _top(ops, conns=()):
    return {"operators": list(ops), "connections": list(conns)}


def _wire(src, dst):
    return {"from": src, "to": dst}


def _box(name):
    return _comp(name, [_op("in1", "in"), _op("out1", "out")], [_wire("in1", "out1")])


N, T = _op("n"), _op("t", "null")
B, B2, S = _op("b", "box", "SOP"), _op("b2", "box", "SOP"), _op("s", "sopto", "CHOP")


def _problems(design):
    """The shared rules as both tools ask them, the ends that name nothing at the end. They
    ask about the design as it is built: a node with a ``"parent"`` is inside it."""
    missing, misfits, tree = [], [], reader.read(design)
    said = wires.design_wire_problems(
        tree.network, None, lambda node, scope=None: input_limits.limits_for_node(node, scope),
        missing=missing, docked={}, written_at=wires.inputs_at(design, tree.copies),
        misfits=misfits)
    return said + [m["sentence"] for m in missing + misfits]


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


def _row(folder, name):
    """The input rows of the one operator of this name."""
    found, = Path(folder).rglob(f"{name}.n")
    text = found.read_text(encoding="utf-8")
    return text.split("inputs\n{\n")[1].split("}")[0].split() if "inputs\n{" in text else []


# ---------------------------------------------------------------------------
# Refused
# ---------------------------------------------------------------------------
# name -> (the design, the wire, the component it is written in, the place it is written)
UP = {
    "in the list": (
        _top([N, _comp("a", [T], [_wire("../n", "t")])]), "'../n' -> 't'", "a",
        "a.connections[0].from"),
    "in inputs": (
        _top([N, _comp("a", [dict(T, inputs=["../n"])])]), "'../n' -> 't'", "a", "a/t.inputs[0]"),
    "two levels down": (
        _top([_comp("x", [N, _comp("a", [T], [_wire("../n", "t")])])]), "'../n' -> 't'", "x/a",
        "x/a.connections[0].from"),
    "two levels up": (
        _top([N, _comp("x", [_comp("a", [T], [_wire("../../n", "t")])])]), "'../../n' -> 't'",
        "x/a", "x/a.connections[0].from"),
    "in a containers entry": (
        {"operators": [N], "containers": [
            {"name": "a", "operators": [T], "connections": [_wire("../n", "t")]}]},
        "'../n' -> 't'", "a", "a.connections[0].from"),
    "in the list above": (
        _top([N, _comp("a", [T])], [_wire("a/../n", "a/t")]), "'a/../n' -> 'a/t'", "a",
        "connections[0].from"),
    "from an Out op above": (
        _top([_box("b"), _comp("a", [T], [_wire("../b/out1", "t")])]), "'../b/out1' -> 't'", "a",
        "a.connections[0].from"),
    "into the second input": (
        _top([N, _comp("a", [_op("m"), _op("t", "composite")],
                       [_wire("m", "t"), _wire("../n", "t/in2")])]),
        "'../n' -> 't/in2'", "a", "a.connections[1].from"),
    "into a component": (
        _top([N, _comp("a", [_box("b")], [_wire("../n", "b")])]), "'../n' -> 'b'", "a",
        "a.connections[0].from"),
    "into an empty component": (
        _top([N, _comp("a", [_op("b", "base", "COMP")], [_wire("../n", "b")])]), "'../n' -> 'b'",
        "a", "a.connections[0].from"),
    "above the design": (
        _top([T], [_wire("../n", "t")]), "'../n' -> 't'", None, "connections[0].from"),
    # CHOP to SOP has an input of its own, for a SOP; its parameter names a CHOP
    "a SOP into a CHOP to SOP": (
        _top([B, _comp("a", [_op("t", "chopto", "SOP")], [_wire("../b", "t")])]),
        "'../b' -> 't'", "a", "a.connections[0].from"),
}


# That a CHOP to SOP has an input is known from the KB.
EACH = pytest.mark.parametrize("name", [
    pytest.param(n, marks=pytest.mark.requires_kb) if "CHOP to SOP" in n else n for n in UP])


@EACH
def test_a_source_above_the_operator_is_refused(name):
    said, = _problems(UP[name][0])
    assert said.startswith(f"Connection {UP[name][1]} starts above ")
    assert "Select operator" in said and f"({UP[name][3]})" in said
    assert ("In op" in said) == (UP[name][2] is not None)
    if UP[name][2]:
        assert f"component '{UP[name][2]}'" in said


@BOTH
@EACH
def test_the_build_says_so_and_writes_no_file(tmp_path, name, mode):
    with pytest.raises(ValueError) as said:
        _write(tmp_path, UP[name][0], mode)
    assert str(said.value) == _problems(UP[name][0])[0]
    assert not list(tmp_path.rglob("*.n"))


@pytest.mark.requires_kb
@pytest.mark.parametrize("name", list(UP))
def test_td_validate_says_the_same(name):
    with pytest.raises(DesignError) as said:
        FormatConverter().from_builder(copy.deepcopy(UP[name][0]))
    assert said.value.problems == _problems(UP[name][0])


@BOTH
@pytest.mark.parametrize("design,place", [
    (_top([T, _comp("a", [N], [_wire("n", "../t")])]), "a.connections[0].to"),
    (_top([N, T, _comp("a", [_op("m")], [_wire("../n", "../t")])]), "a.connections[0].to"),
    (_top([N], [_wire("n", "../t")]), "connections[0].to"),
], ids=["out of a component", "both ends above", "out of the design"])
def test_a_target_above_is_refused(tmp_path, design, place, mode):
    """td_validate called it valid; the build stopped, after it had written the files."""
    said, = _problems(design)
    assert "ends above" in said and f"({place})" in said
    with pytest.raises(ValueError) as built:
        _write(tmp_path, design, mode)
    assert str(built.value) == said and not list(tmp_path.rglob("*.n"))


def test_a_target_that_names_nothing_is_said_alone():
    """What the source is for depends on the target, so that comes first."""
    said, = _problems(_top([N, _comp("a", [_op("m")], [_wire("../n", "zzz")])]))
    assert "the target 'zzz' names no operator inside 'a'" in said


# ---------------------------------------------------------------------------
# Kept
# ---------------------------------------------------------------------------
@BOTH
@pytest.mark.parametrize("design", [
    _top([_comp("a", [N, T], [_wire("../a/n", "t")])]),
    _top([_comp("a", [N, dict(T, inputs=["../a/n"])])]),
    _top([_comp("a", [N, T], [_wire("n", "../a/t")])]),
    _top([_comp("x", [_comp("a", [N, T], [_wire("../../x/a/n", "t")])])]),
    _top([_comp("a", [N, _comp("a", [N, T], [_wire("../a/n", "t")])])]),
    _top([N, T], [_wire("../project1/n", "t")]),
], ids=["source", "inputs", "target", "two levels", "a in a", "top level"])
def test_a_path_that_comes_back_to_its_own_level_is_the_name(tmp_path, design, mode):
    assert _problems(design) == []
    assert _row(_write(tmp_path, design, mode), "t") == ["0", "n"]


@pytest.mark.requires_kb
def test_td_validate_reads_that_path_as_the_name_too():
    up, plain = (FormatConverter().from_builder(_top([N, T], [_wire(source, "t")])).connections
                 for source in ("../project1/n", "n"))
    assert [(c.source, c.target) for c in up] == [(c.source, c.target) for c in plain] != []


def test_a_wire_that_repeats_a_reference_joins_two_families():
    """Beyond the inputs the operator has, and named by a parameter: as at its own level."""
    render = _op("r", "render", parameters={"geometry": "../g"})
    said, = _problems(_top([_op("g", "geo", "COMP"), _comp("a", [render], [_wire("../g", "r")])]))
    assert said.startswith("Cannot connect COMP to TOP: '../g' (COMP) feeds 'a/r' (TOP).")


CONVERSION = {
    "in the list": _top([B, _comp("a", [S], [_wire("../b", "s")])]),
    "in inputs": _top([B, _comp("a", [dict(S, inputs=["../b"])])]),
    "the component's own name": _top([B, _comp("a", [S], [_wire("../b", "a/s")])]),
    "an input by name": _top([B, _comp("a", [S], [_wire("../b", "s/in1")])]),
    "in the list above": _top([B, _comp("a", [S])], [_wire("a/../b", "a/s")]),
}


@BOTH
@pytest.mark.parametrize("name", list(CONVERSION))
def test_a_conversion_operator_reads_its_source_from_above(tmp_path, monkeypatch, name, mode):
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    assert _problems(CONVERSION[name]) == []
    parm, = _write(tmp_path, CONVERSION[name], mode).rglob("s.parm")
    assert "op('../b')" in parm.read_text(encoding="utf-8")


SHAPE = _comp("shape", [B, _op("out1", "out", "SOP")], [_wire("b", "out1")])
MANY = _comp("shape", [_op("out1", "out", "SOP"), _op("out2", "out", "SOP")])


@BOTH
@pytest.mark.parametrize("source,depth", [
    ("../shape", 1), ("../shape/out1", 1), ("../../shape", 2)])
def test_a_component_above_is_read_through_its_out_op(tmp_path, monkeypatch, source, depth, mode):
    """The build wrote ``op('../shape')``. The operator stayed empty in TouchDesigner
    2025.33550 ("Invalid Input SOP"), and was full with ``op('../shape/out1')``."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    inner = _comp("a", [S], [_wire(source, "s")])
    design = _top([SHAPE, inner if depth == 1 else _comp("x", [inner])])
    assert _problems(design) == []
    parm, = _write(tmp_path, design, mode).rglob("s.parm")
    assert f"op('{'../' * depth}shape/out1')" in parm.read_text(encoding="utf-8")


@BOTH
@pytest.mark.parametrize("shape,source,words", [
    (MANY, "../shape", "\"from\": \"../shape/out1\""),
    (MANY, "../shape/out9", "'shape' Out ops: ['out1', 'out2']"),
    (_comp("shape", [B]), "../shape", "no Out op"),
], ids=["two Out ops", "no such Out op", "no Out op"])
def test_a_component_above_with_no_one_out_op_is_refused(tmp_path, shape, source, words, mode):
    design = _top([shape, _comp("a", [S], [_wire(source, "s")])])
    said, = _problems(design)
    assert words.lower() in said.lower()
    with pytest.raises(ValueError) as built:
        _write(tmp_path, design, mode)
    assert str(built.value) == said and not list(tmp_path.rglob("*.n"))


@pytest.mark.parametrize("node,wire,said", [
    (dict(S, parameters={"sop": "../b2"}), "../b", "name two operators, '../b' and '../b2'"),
    (S, "../zzz", "the source 'zzz' names no operator at the top level"),
    (S, "../b/x", "the source 'b/x' names no operator at the top level"),
], ids=["its parameter names another", "nothing up there", "nothing in it"])
def test_a_conversion_operator_that_would_read_nothing_is_refused(node, wire, said):
    got, = _problems(_top([B, B2, _comp("a", [node], [_wire(wire, "s")])]))
    assert said in got


@pytest.mark.parametrize("value", ["../b", "op('../b')", "/project1/b"])
def test_a_conversion_operator_whose_parameter_names_the_same_source(value):
    node = dict(S, parameters={"sop": value})
    assert _problems(_top([B, _comp("a", [node], [_wire("../b", "s")])])) == []


@pytest.mark.parametrize("family,reads", [
    ("SOP", None), ("TOP", "Cannot connect TOP to CHOP: "),
    ("CHOP", "Connection '../b' -> 's' starts above")])
def test_only_the_family_it_reads_sets_the_parameter_from_above(tmp_path, monkeypatch, family,
                                                                reads):
    """Ticket 174 one level up: a wire that sets nothing is a wire between two families."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    design = _top([_op("b", "null", family), _comp("a", [S], [_wire("../b", "s")])])
    said = _problems(design)
    if not reads:
        assert said == []
        parm, = _write(tmp_path, design, "toe").rglob("s.parm")
        assert "op('../b')" in parm.read_text(encoding="utf-8")
    else:
        assert len(said) == 1 and said[0].startswith(reads), said


# ---------------------------------------------------------------------------
# The "parent" form: an end above is read from inside the component of the other end
# ---------------------------------------------------------------------------
P = _op("p", "base", "COMP")


@BOTH
@pytest.mark.parametrize("target", [dict(T, parent="p"), dict(T, parent="p", inputs=["../n"])],
                         ids=["in the list", "in inputs"])
def test_a_source_above_a_named_parent_is_refused(tmp_path, target, mode):
    listed = [] if "inputs" in target else [_wire("../n", "t")]
    said, = _problems(_top([N, P, target], listed))
    assert "starts above component 'p'" in said
    with pytest.raises(ValueError) as built:
        _write(tmp_path, _top([N, P, target], listed), mode)
    assert str(built.value) == said and not list(tmp_path.rglob("*.n"))


@BOTH
@pytest.mark.parametrize("ends", [("../p/n", "t"), ("../project1/p/n", "t"), ("../p/n", "p/t"),
                                  ("n", "../p/t")])
def test_a_path_from_above_back_into_the_parent_is_the_name(tmp_path, ends, mode):
    design = _top([P, dict(N, parent="p"), dict(T, parent="p")], [_wire(*ends)])
    assert _problems(design) == []
    assert _row(_write(tmp_path, design, mode), "t") == ["0", "n"]


@BOTH
@pytest.mark.parametrize("order", [1, -1], ids=["the one above first", "the one beside first"])
@pytest.mark.parametrize("source,reads", [
    ("b", "op('b')"), ("p/b", "op('b')"), ("../p/b", "op('b')"), ("../b", "op('../b')")])
def test_a_conversion_operator_with_a_parent_reads_the_one_it_names(
        tmp_path, monkeypatch, order, source, reads, mode):
    """``b`` stands in ``p``, beside the operator (tickets 174 and 217), and above it.
    ``../b`` is the one above, as in the list of ``p`` itself (ticket 97)."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    design = _top([P, dict(S, parent="p"), *[B, dict(B, parent="p")][::order]],
                  [_wire(source, "s")])
    assert _problems(design) == []
    parm, = _write(tmp_path, design, mode).rglob("s.parm")
    assert parm.parent.parent.name == ("p" if mode == "tox" else "project1")
    assert reads in parm.read_text(encoding="utf-8")


@pytest.mark.parametrize("ends", [("b", "../t"), ("p/b", "../t")])
def test_a_target_above_a_named_parent_is_the_one_above(ends):
    design = _top([P, dict(N, name="b", parent="p"), T, dict(T, parent="p")], [_wire(*ends)])
    said, = _problems(design)
    assert "ends above component 'p'" in said


def test_a_name_that_stands_beside_only_is_not_found_above():
    design = _top([P, dict(S, parent="p"), dict(B, parent="p")], [_wire("../b", "s")])
    said, = _problems(design)
    assert "the source 'b' names no operator at the top level" in said and "['p']" in said


@BOTH
def test_an_operator_above_with_the_target_s_name_is_not_the_target(tmp_path, monkeypatch, mode):
    """``s`` stands above and in ``p``: ``../b`` can only be read from inside ``p``."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    design = _top([P, B, S, dict(S, parent="p")], [_wire("../b", "s")])
    assert _problems(design) == []
    above, inside = sorted(_write(tmp_path, design, mode).rglob("s.parm"),
                           key=lambda f: len(f.parts))
    assert "op('../b')" in inside.read_text(encoding="utf-8")
    assert "op(" not in above.read_text(encoding="utf-8")


@BOTH
def test_two_levels_above_a_named_parent_is_above_the_design(tmp_path, monkeypatch, mode):
    """Beside the built file, where nothing is known here: valid for a conversion operator,
    whose parameter takes the name as it is written, and no wire for any other operator."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)
    design = _top([P, dict(S, parent="p")], [_wire("../../b", "s")])
    assert _problems(design) == []
    parm, = _write(tmp_path, design, mode).rglob("s.parm")
    assert "op('../../b')" in parm.read_text(encoding="utf-8")
    design["operators"][1] = dict(T, name="s", parent="p")
    said, = _problems(design)
    assert "'p/../../b' -> 'p/s' starts above" in said
