"""Ticket 238: a conversion operator's check knows what a loaded component gives out.

A conversion operator reads the operator its source parameter names. A wire from another
one is refused, for it would do nothing, unless it is an input of the operator's own (CHOP
to SOP takes a SOP, TOP to CHOP a CHOP). Out of a palette component that was not judged: its
family was "not known" to this check, though the registry has it and the check of the
families (ticket 216) reads it.

Everything but the last tests runs without a knowledge base.
"""
import asyncio
import copy
import json
import logging
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core import input_limits, wires  # noqa: E402
from core.component_registry import load_registry  # noqa: E402
from core.design import read  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])


def _registered(*outs, method="live"):
    return {"source": "project", "tox_path": "tox/a.tox", "wrapper": False,
            "inner_type": "COMP:base", "inputs": [], "harvest": {"method": method},
            "outputs": [{"index": i, "out_op": name, "family": family}
                        for i, (name, family) in enumerate(outs)]}


REGISTRY = {"components": {
    "pictures": _registered(("out_source", "TOP"), ("out_uvs", "TOP")),
    "slider": _registered(("valueOut", "CHOP")),
    "waves": _registered(("left", "CHOP"), ("right", "CHOP")),
    "shape": _registered(("out1", "SOP")),
    "mixed": _registered(("image", "TOP"), ("level", "CHOP")),
    "by_name": _registered(("a", "TOP"), ("b", "TOP"), method="offline_manifest"),
    "untold": _registered(("out1", "")),
}, "skipped": []}


@pytest.fixture(autouse=True)
def _registry(monkeypatch):
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: REGISTRY)
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)


def _op(name, family, kind, **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, *ops, conns=()):
    return _op(name, "COMP", "base", operators=list(ops), connections=_wires(conns))


def _wires(conns):
    return [{"from": a, "to": b} for a, b in conns]


def _top(*ops, conns=()):
    return {"operators": list(ops), "connections": _wires(conns)}


def _places(wire, *ops):
    """The wire into ``x``, the last operator, at each place it can be written: (the path
    of ``x``, the wire as it is written there, the design)."""
    *others, x = ops
    fed = dict(x, inputs=[wire])
    return [("x", wire, _top(*ops, conns=[(wire, "x")])),
            ("x", wire, _top(*others, fed)),
            ("k/x", wire, _top(_comp("k", *ops, conns=[(wire, "x")]))),
            ("j/k/x", wire, _top(_comp("j", _comp("k", *others, fed)))),
            ("k/x", f"../{wire}", _top(others[0], _comp("k", *others[1:], x,
                                                        conns=[(f"../{wire}", "x")])))]


def _write(folder, design, mode):
    """The folder of files the build writes (nothing is collapsed)."""
    if mode == "tox":
        b = ToxBuilder(str(folder), verbose=False)
        b._collapse_tox = lambda n: None
        b.build_tox(copy.deepcopy(design), "p")
    else:
        b = bridge.ToeBuilderBridge(folder, verbose=False)
        b._collapse = lambda n: None
        b.build_from_design(copy.deepcopy(design), "p")
    return b.project_dir / ("p" if mode == "tox" else "project1")


def _rules(design, notes=None, **kw):
    """What td_validate says of the wires: its own reading of the registry."""
    converter, cache = FormatConverter(registry=types.SimpleNamespace(),
                                       component_registry=lambda: REGISTRY), {}
    return wires.design_wire_problems(
        copy.deepcopy(design), lambda node: converter._wire_component_inputs(node, cache),
        input_limits.limits_for_node, notes=notes, misfits=[], **kw)


def _refused(folder, design, mode):
    """The one sentence both tools refuse the design in; the build wrote no operator."""
    said, = _rules(design)
    with pytest.raises(ValueError) as stopped:
        _write(folder, design, mode)
    assert said in str(stopped.value)
    assert not list(folder.rglob("*.n"))
    return said


# palette component, the wire out of it, the conversion operator, its source parameter and
# the operator that names, the Out op the wire comes from
ANOTHER = {
    "a TOP output": ("pictures", "b", ("CHOP", "CHOP:topto"), "top", "n", "out_source"),
    "a TOP output by name": (
        "pictures", "b/out_uvs", ("CHOP", "CHOP:topto"), "top", "n", "out_uvs"),
    "its other output": (
        "pictures", "b/out_source", ("CHOP", "CHOP:topto"), "top", "b/out_uvs", "out_source"),
    "its other output, the first one left out": (
        "pictures", "b", ("CHOP", "CHOP:topto"), "top", "b/out_uvs", "out_source"),
    "a CHOP output": ("slider", "b", ("SOP", "SOP:chopto"), "chop", "n", "valueOut"),
    "one of two families": (
        "mixed", "b/image", ("CHOP", "CHOP:topto"), "top", "n", "image"),
    "a component whose order is not known": (
        "by_name", "b/b", ("CHOP", "CHOP:topto"), "top", "n", "b"),
    "into an operator with no input": (
        "waves", "b", ("TOP", "TOP:chopto"), "chop", "b/right", "left"),
}


@BOTH
@pytest.mark.parametrize("case", list(ANOTHER))
def test_a_wire_from_another_operator_is_refused(tmp_path, mode, case):
    key, wire, (family, kind), parameter, named, out_op = ANOTHER[case]
    ops = [{"name": "b", "palette": key}, _op("n", parameter.upper(), "noise"),
           _op("x", family, kind, parameters={parameter: named})]
    for i, (at, written, design) in enumerate(_places(wire, *ops)):
        up = written[:-len(wire)]
        if up and named != "n":     # seen from inside the component, b is one level up
            design["operators"][1]["operators"][-1]["parameters"] = {parameter: up + named}
        said = _refused(tmp_path / str(i), design, mode)
        assert f"Connection '{written}' -> 'x' and the \"{parameter}\" parameter of '{at}'" in said
        assert f"name two operators, '{up}b/{out_op}' and '" in said, at


@BOTH
def test_a_plain_operator_and_a_component_of_the_design_get_the_same_answer(tmp_path, mode):
    n, x = _op("n", "TOP", "noise"), _op("x", "CHOP", "CHOP:topto", parameters={"top": "n"})
    made = _comp("b", _op("g", "TOP", "noise"), _op("out1", "TOP", "out"), conns=[("g", "out1")])
    for i, (b, source) in enumerate(((_op("b", "TOP", "noise"), "b"), (made, "b/out1"),
                                     ({"name": "b", "palette": "pictures"}, "b/out_source"))):
        said = _refused(tmp_path / str(i), _top(b, n, x, conns=[("b", "x")]), mode)
        assert f"name two operators, '{source}' and 'n'" in said


def test_a_wire_that_leaves_the_choice_open_is_told_that_alone(tmp_path):
    """Of two Out ops whose order is not known, or of a component of the design, a wire that
    names none comes from neither: only the Out op to name is asked for."""
    x = _op("x", "CHOP", "CHOP:topto", parameters={"top": "b/b"})
    outs = [_op(name, "TOP", "out") for name in "ab"]
    for b in ({"name": "b", "palette": "by_name"}, _comp("b", *outs)):
        said = _rules(_top(_comp("k", b, x, conns=[("b", "x")])))
        assert len(said) == 1 and "out ops" in said[0].lower(), said


@BOTH
@pytest.mark.parametrize("named", ["b", "b/out_source", "op('b')", "op('b/out_source')",
                                   {"expr": "op('b/out_source')"}])
def test_the_operator_the_wire_comes_from_stays_valid(tmp_path, mode, named):
    x = _op("x", "CHOP", "CHOP:topto", parameters={"top": named})
    for i, wire in enumerate(("b", "b/out_source")):
        design = _top({"name": "b", "palette": "pictures"}, x, conns=[(wire, "x")])
        assert _rules(design) == []
        assert (_write(tmp_path / str(i), design, mode) / "x.n").exists()


@BOTH
@pytest.mark.parametrize("key,out_op,family,kind,parameter", [
    ("shape", "out1", "SOP", "SOP:chopto", "chop"),
    ("slider", "valueOut", "CHOP", "CHOP:topto", "top"),
    ("mixed", "level", "CHOP", "CHOP:topto", "top")])
def test_a_wire_into_its_own_input_stays_valid(tmp_path, mode, key, out_op, family, kind,
                                               parameter):
    """Like a Sphere SOP into a CHOP to SOP: the shape it changes, whatever ``chop`` names."""
    ops = [{"name": "b", "palette": key}, _op("n", parameter.upper(), "noise"),
           _op("x", family, kind, parameters={parameter: "n"})]
    for i, (at, written, design) in enumerate(_places(f"b/{out_op}", *ops)[:4]):
        assert _rules(design) == [], at
        root = _write(tmp_path / str(i), design, mode)
        assert f"0\tb/{out_op}" in (root / f"{at}.n").read_text(encoding="utf-8"), at
        assert f"{parameter} 0 n" in (root / f"{at}.parm").read_text(encoding="utf-8"), at


@BOTH
def test_a_component_nobody_can_read_is_never_refused_for_its_family(tmp_path, mode):
    """An external .tox that is not there, one td_validate does not open, and a registered
    component whose family nobody wrote down."""
    loaded = _op("b", "COMP", "base", external_tox="not_there.tox")
    for i, b in enumerate((loaded, {"name": "b", "palette": "untold"})):
        for family, kind, parameter in (("CHOP", "CHOP:topto", "top"),
                                        ("SOP", "SOP:chopto", "chop")):
            ops = b, _op("n", parameter.upper(), "noise"), _op("x", family, kind,
                                                               parameters={parameter: "n"})
            for j, design in enumerate((_top(*ops, conns=[("b/out1", "x")]),
                                        _top(_comp("k", *ops, conns=[("b/out1", "x")])))):
                assert _rules(design) == []
                _write(tmp_path / f"{i}{j}{kind.replace(':', '')}", design, mode)


@BOTH
def test_the_build_judges_an_external_tox_it_can_read(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(bridge, "_load_external_manifest", lambda path: {
        "manifest": {"inputs": [], "outputs": [{"name": "out1", "op_type": "TOP:out"}],
                     "families": {}, "operator_count": 2, "connection_count": 0,
                     "interface_path": "/b", "wrapper": False, "summary": ""},
        "inner_type": "COMP:base", "subcompname": None})
    (tmp_path / "b.tox").write_text("stub", encoding="utf-8")
    design = _top(_op("b", "COMP", "base", external_tox=(tmp_path / "b.tox").as_posix()),
                  _op("n", "TOP", "noise"),
                  _op("x", "CHOP", "CHOP:topto", parameters={"top": "n"}), conns=[("b", "x")])
    with pytest.raises(ValueError, match="name two operators, 'b/out1' and 'n'"):
        _write(tmp_path / "out", design, mode)


def test_the_note_about_no_source_knows_the_output_too():
    """A SOP into a CHOP to SOP is no source, and the build sets none from it."""
    for key, noted in (("shape", True), ("slider", False), ("untold", False)):
        notes = []
        design = _top({"name": "b", "palette": key}, _op("x", "SOP", "SOP:chopto"),
                      conns=[("b", "x")])
        assert _rules(design, notes) == []
        assert [("'b' -> 'x'" in n and '"chop"' in n) for n in notes] == [True] * noted, key


@pytest.mark.parametrize("order", [1, -1], ids=["p first", "q first"])
def test_of_one_name_in_two_parents_each_has_its_own_output(tmp_path, order):
    """The "parent" form: ``b`` in ``p`` gives a TOP, ``b`` in ``q`` a CHOP."""
    found = [{"name": "b", "palette": "pictures", "parent": "p"},
             {"name": "b", "palette": "slider", "parent": "q"}][::order]
    comps = _op("p", "COMP", "base"), _op("q", "COMP", "base")
    for parent, refused in (("p", True), ("q", False)):
        design = _top(*comps, *found, _op("n", "TOP", "noise", parent=parent),
                      _op("x", "CHOP", "CHOP:topto", parent=parent, parameters={"top": "n"}),
                      conns=[(f"{parent}/b", f"{parent}/x")])
        said = _rules(read(design).network)      # both builds read the form so (ticket 97)
        assert ["name two operators, " in s for s in said] == [True] * refused, said


# ---------------------------------------------------------------------------
# With the registry that ships
# ---------------------------------------------------------------------------

@pytest.mark.requires_kb
@pytest.mark.parametrize("gives,family,kind,parameter", [
    ("TOP", "CHOP", "topto", "top"), ("CHOP", "SOP", "chopto", "chop")])
def test_td_validate_reads_the_registered_output(server, gives, family, kind, parameter):
    key, out_op = next(
        (key, spec["outputs"][0]["out_op"])
        for key, spec in sorted(load_registry()["components"].items())
        if spec.get("outputs") and spec["outputs"][0].get("family") == gives)
    ops = ({"name": "b", "palette": key}, _op("n", gives, "noise"),
           _op("x", family, kind, parameters={parameter: "n"}))
    for _at, _written, design in _places("b", *ops):
        got = json.loads(asyncio.run(server.call_tool("td_validate", {"network": design}))[0].text)
        assert got["valid"] is False
        said, = [e["message"] for e in got["errors"]]
        assert "name two operators, " in said and f"b/{out_op}' and 'n'" in said
