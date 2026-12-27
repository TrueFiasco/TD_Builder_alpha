"""Ticket 299: a wire at a component that one of its parameters fills.

``externaltox`` and ``clone`` put the operators into a component when TouchDesigner loads the
file. Read in TouchDesigner 2025.33550 from built files:

* A wire of data between two such components is dropped without an error: Base, Geometry,
  Null, Blend, Container and Text COMPs, by either parameter. Both tools wrote it with the
  warning "was not checked", or without a word (``s`` into ``t/in1``). Both refuse it now, with
  the way out that was read to work. Only a pair of one type, filled by one parameter, was read;
  any other keeps the warning.
* ``externaltox`` gives the component the type its ``.tox`` holds. A Geometry COMP filled with
  a Base COMP is a Base COMP, which has no parent: the parent wire into it or out of it is
  gone. Both tools say so. A clone keeps its type, for its master must be of the same one.

The rules are the shared ones of ``core/wires.py``. KB-free: what a component holds is read
from the design.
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

from core import wires  # noqa: E402
from core.format_converter import DesignError, FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.component_source_validator import ComponentSourceValidator  # noqa: E402

MODES = ("toe", "tox")      # each case asks both builds
LEVELS = pytest.mark.parametrize("path", ["", "a", "x/a"], ids=["top", "one down", "two down"])


@pytest.fixture(autouse=True)
def _names_without_the_kb(monkeypatch):
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, given: given)


def _op(name, kind, family="COMP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _filled(name, kind, by="externaltox", **more):
    value = {"externaltox": "x.tox", "clone": "../k", "file": "x.tox"}[by]
    return _op(name, kind, parameters={by: value, **more})


def _full(name, kind, *inner):
    return _op(name, kind, operators=[_op(*w.split(":")) for w in inner], connections=[])


def _at(path, ops, wire):
    """The operators at this path, "" for the top level, and the one wire between them."""
    ops, conns = copy.deepcopy(list(ops)), [{"from": wire[0], "to": wire[1]}]
    for name in reversed([p for p in path.split("/") if p]):
        ops, conns = [_op(name, "base", operators=ops, connections=conns)], []
    return {"operators": ops, "connections": conns}


def _build(folder, design, mode):
    folder.mkdir(exist_ok=True)
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda name: None
        b.build_tox(copy.deepcopy(design), "p")
        return b
    b = bridge.ToeBuilderBridge(folder, verbose=False)
    b._collapse = lambda name: None
    b.build_from_design(copy.deepcopy(design), "p")
    return b


def _validated(design):
    """(what td_validate refuses the wires with, what it warns of: (code, sentence, place))."""
    try:
        network = FormatConverter(registry=object()).from_builder(copy.deepcopy(design))
    except DesignError as e:
        return list(e.problems), []
    report = ComponentSourceValidator().validate(network)
    families = [m["sentence"] for m in network.two_family_wires]
    return ([m["sentence"] for m in network.missing_ends] + families
            + [e.message for e in report.errors],
            [(w.code, w.message, w.location) for w in report.warnings])


def _both_refuse(tmp_path, design):
    """The one sentence both tools stop with, the build before it writes a file."""
    problems, _ = _validated(design)
    for mode in MODES:
        with pytest.raises(ValueError) as stopped:
            _build(tmp_path / mode, design, mode)
        assert problems == [str(stopped.value)]
    assert not list(tmp_path.rglob("*.n"))
    return problems[0]


def _both_warn(tmp_path, design):
    """The warnings of both tools about the wire, in the same words, and the rows of 't'."""
    problems, warnings = _validated(design)
    assert problems == []
    for mode in MODES:
        b = _build(tmp_path / mode, design, mode)
        assert [f"{said[:-1]} ({place})." for _, said, place in warnings] == [
            w for w in b.build_warnings if w.startswith("Connection")]
    toe, tox = ([row for block in re.findall(r"^inputs\n\{\n(.*?)^\}", node.read_text(
        encoding="utf-8"), re.S | re.M) for row in block.splitlines()]
        for node in tmp_path.rglob("t.n"))
    assert toe == tox
    return [said for _, said, _ in warnings], toe


# --------------------------------------------------------------------------------------
# A wire of data between two of them
# --------------------------------------------------------------------------------------

# What both ends are and what fills both: read to be dropped, and nothing else is refused.
READ = [(kind, by) for kind in ("base", "geo", "null", "blend", "container", "text")
        for by in ("externaltox", "clone")]
SPELLED = pytest.mark.parametrize("wire", [
    ("s/out1", "t/in1"), ("s/out1", "t"), ("s/picture", "t"), ("s", "t/in1")], ids="->".join)
WAY = {"externaltox": "give the file of '{}t' in the \"external_tox\" field instead",
       "clone": "list the In and Out ops of '{}t' inside it as well"}
NOT_LISTED = ("null", "blend", "text")      # what a clone of these lists was not read


@SPELLED
@pytest.mark.parametrize("kind, by, path", [(*pair, "a") for pair in READ] + [
    ("geo", "clone", ""), ("geo", "clone", "x/a")])
def test_a_wire_of_data_between_two_filled_ones_is_refused(tmp_path, kind, by, wire, path):
    design = _at(path, [_filled("s", kind, by), _filled("t", kind, by)], wire)
    said = _both_refuse(tmp_path, design)
    at = f"{path}/" if path else ""
    assert said.startswith(f"Connection '{wire[0]}' -> '{wire[1]}'")
    for part in (f"the \"{by}\" parameter fills both '{at}s' and '{at}t'",
                 "drops a wire of data between them without an error",
                 f"save the component that '{at}t' clones as a .tox"
                 if by == "clone" and kind in NOT_LISTED else WAY[by].format(at),
                 f"\"to\": \"{wire[1] if '/' in wire[1] else 't/in1'}\""):
        assert part in said
    assert "not checked" not in said


# Two parameters, two types, and types that were not read: as before ticket 299.
UNREAD = {
    "a .tox beside a clone": [_filled("s", "base"), _filled("t", "base", "clone")],
    "a clone beside a .tox": [_filled("s", "geo", "clone"), _filled("t", "geo")],
    "two types": [_filled("s", "base", "clone"), _filled("t", "geo", "clone")],
    "a Camera COMP": [_filled("s", "cam"), _filled("t", "cam")],
    "a Button COMP": [_filled("s", "button", "clone"), _filled("t", "button", "clone")],
    "a Window COMP": [_filled("s", "window", "clone"), _filled("t", "window", "clone")],
    "an Engine COMP": [_filled("s", "engine", "file"), _filled("t", "engine", "file")],
}


@pytest.mark.parametrize("wire, path", [(("s/out1", "t/in1"), ""), (("s/out1", "t"), "a")])
@pytest.mark.parametrize("name", UNREAD)
def test_a_pair_nobody_read_is_built_with_a_warning(tmp_path, name, wire, path):
    (said,), rows = _both_warn(tmp_path, _at(path, UNREAD[name], wire))
    assert rows == ["0\ts/out1"] and "was not checked" in said


@pytest.mark.parametrize("name", UNREAD)
def test_there_the_component_alone_is_no_source(tmp_path, name):
    """The build wrote ``0 s``, the parent wire. What it says to write is the wire above."""
    said = _both_refuse(tmp_path, _at("a", UNREAD[name], ("s", "t/in1")))
    assert "never itself a data source; name its Out op, e.g. \"from\": \"s/out1\"" in said
    assert "drops" not in said and "contains no" not in said


OFF = [False, 0, "off", "0", {"value": False}, {"raw": "off"}]


@LEVELS
@pytest.mark.parametrize("wire", [("s/out1", "t/in1"), ("s/out1", "t"), ("s", "t")], ids="->".join)
def test_a_tox_that_is_not_loaded_fills_nothing(tmp_path, wire, path):
    """Both are told what two empty ones are, in the same words."""
    off = {"enableexternaltox": False}
    said = _both_refuse(tmp_path, _at(path, [_filled("s", "base", **off),
                                             _filled("t", "base", **off)], wire))
    assert said == _both_refuse(tmp_path, _at(path, [_op("s", "base"), _op("t", "base")], wire))
    assert "externaltox" not in said


@pytest.mark.parametrize("value", OFF, ids=str)
def test_however_the_switch_is_written(value):
    assert wires.filled_by(_filled("s", "base", enableexternaltox=value)) is None
    both = _filled("s", "base", enableexternaltox=value, clone="../k")
    assert wires.filled_by(both) == "clone"


@pytest.mark.parametrize("value", [True, 1, "on", {"value": True}, {"expr": "me.digits"},
                                   {"value": 0, "expr": "me.digits"},
                                   {"value": "0", "mode": "expression"}], ids=str)
def test_a_switch_that_is_not_plainly_off_loads_it(value):
    """An expression can come out either way: the component counts as filled."""
    assert wires.filled_by(_filled("s", "base", enableexternaltox=value)) == "externaltox"


@LEVELS
@pytest.mark.parametrize("wire", [("s/out1", "t/in1"), ("s/out1", "t")], ids="->".join)
def test_the_way_out_it_names_is_built(tmp_path, wire, path):
    """For a clone: the target lists its In and Out ops as well (read: the picture arrives)."""
    ops = [_filled("s", "geo", "clone"),
           dict(_full("t", "geo", "in1:in:TOP", "out1:out:TOP"), parameters={"clone": "../k"})]
    design = _at(path, ops, wire)
    assert _validated(design)[0] == []
    for mode in MODES:
        _build(tmp_path / mode, design, mode)
        network, = (tmp_path / mode).rglob("t.network")
        assert re.search(r"0 \ts/out1\n\tin1\n\tTOP", network.read_text(encoding="utf-8"))


@LEVELS
@pytest.mark.parametrize("kind", ["base", "geo"])
def test_an_empty_component_into_the_in_op_of_a_filled_one(tmp_path, kind, path):
    """The build wrote it as ``0 s``, the parent wire, and td_validate took it below the top
    level. The empty one has no Out op, as when the wire names the component alone."""
    said = _both_refuse(tmp_path, _at(path, [_op("s", kind), _filled("t", kind)], ("s", "t/in1")))
    assert f"'{path + '/' if path else ''}s' contains no Out operators" in said


# --------------------------------------------------------------------------------------
# A wire that names two of them, and no In or Out op
# --------------------------------------------------------------------------------------

@pytest.mark.parametrize("by, path", [("externaltox", ""), ("clone", "a")])
@pytest.mark.parametrize("kinds", [("base", "base"), ("geo", "base"), ("container", "geo"),
                                   ("null", "constraint"), ("engine", "engine")], ids="-".join)
def test_a_wire_that_may_be_no_parent_wire_is_not_judged(tmp_path, kinds, by, path):
    """A .tox decides the type, so two Base COMPs in the design can be two objects."""
    ops = [_filled("s", kinds[0], by), _filled("t", kinds[1], by)]
    (said,), rows = _both_warn(tmp_path, _at(path, ops, ("s", "t")))
    assert rows == ["0\ts"] and "was not checked" in said and "Base COMP" not in said


@pytest.mark.parametrize("kind, path", [("geo", ""), ("container", "a"), ("text", "x/a")])
def test_the_parent_wire_of_two_clones_stays_as_it_was(tmp_path, kind, path):
    """A clone keeps its type (read), so nothing is said of it."""
    ops = [_filled("s", kind, "clone"), _filled("t", kind, "clone")]
    (said,), rows = _both_warn(tmp_path, _at(path, ops, ("s", "t")))
    assert rows == ["0\ts"] and "no data goes through it" in said and "type" not in said


# --------------------------------------------------------------------------------------
# The .tox decides the type
# --------------------------------------------------------------------------------------

TYPED = {   # the ends -> those whose type the .tox decides
    "into a filled one": ([_op("s", "null"), _filled("t", "geo")], "'{}t'"),
    "out of a filled one": ([_filled("s", "geo"), _op("t", "null")], "'{}s'"),
    "from one that lists a SOP": ([_full("s", "geo", "b:box:SOP"), _filled("t", "geo")], "'{}t'"),
    "a panel": ([_op("s", "text"), _filled("t", "container")], "'{}t'"),
    "out of a panel": ([_filled("s", "container"), _full("t", "container")], "'{}s'"),
    "both": ([_filled("s", "geo"), _filled("t", "geo")], "'{0}s' and '{0}t'"),
    "both panels": ([_filled("s", "container"), _filled("t", "container")], "'{0}s' and '{0}t'"),
    "one of the two is a clone": (
        [_filled("s", "geo", "clone"), _filled("t", "geo")], "'{}t'"),
}


@LEVELS
@pytest.mark.parametrize("name", TYPED)
def test_a_parent_wire_hangs_on_the_type_in_the_tox(tmp_path, name, path):
    ops, typed = TYPED[name]
    (said,), rows = _both_warn(tmp_path, _at(path, ops, ("s", "t")))
    assert rows == ["0\ts"]
    at = f"{path}/" if path else ""
    assert "is the parent wire" in said and "Base COMP" in said
    assert f"takes the type of {typed.format(at)} from" in said


@pytest.mark.parametrize("off", OFF, ids=str)
def test_a_tox_that_is_not_loaded_decides_nothing(tmp_path, off):
    """Read: with the loading switched off the wire stays."""
    ops = [_op("s", "null"), _filled("t", "geo", enableexternaltox=off)]
    assert _both_warn(tmp_path, _at("", ops, ("s", "t"))) == ([], ["0\ts"])


@pytest.mark.parametrize("ops", [
    [_op("s", "null"), dict(_filled("t", "geo"), expressions={"enableexternaltox": "me.digits"})],
    [_op("s", "null"), _op("t", "geo", expressions={"externaltox": "'x.tox'"})]],
    ids=["the loading", "the file"])
def test_an_expression_can_come_out_either_way(tmp_path, ops):
    (said,), _rows = _both_warn(tmp_path, _at("", ops, ("s", "t")))
    assert "takes the type of 't' from" in said


@pytest.mark.parametrize("ops", [
    [_op("s", "engine"), _filled("t", "geo")], [_filled("s", "geo"), _op("t", "engine")],
    [_op("s", "null"), _filled("t", "engine")]], ids=["from an Engine", "into one", "a filled one"])
def test_a_type_nobody_read_is_no_parent_wire(tmp_path, ops):
    """The build writes it as before, and nothing is claimed of it."""
    assert _both_warn(tmp_path, _at("", ops, ("s", "t"))) == ([], ["0\ts"])


def test_nor_does_the_master_of_a_clone(tmp_path):
    ops = [_op("s", "null"), _filled("t", "geo", "clone")]
    assert _both_warn(tmp_path, _at("", ops, ("s", "t"))) == ([], ["0\ts"])


def test_it_is_said_beside_an_op_that_stays_without_a_wire(tmp_path):
    """One wire, one warning: the Out op of 's' feeds nothing, and 't' may lose its parent."""
    ops = [_full("s", "geo", "out1:out:SOP"), _filled("t", "geo")]
    (said,), _rows = _both_warn(tmp_path, _at("", ops, ("s", "t")))
    assert "Out op ['out1'] of 's' feeds nothing" in said
    assert "takes the type of 't' from" in said
