"""Ticket 173: a wire belongs to the operators of its own level, whatever else in the
design, or the project itself, has the same name.

The builder kept every wire under the name of the container right above it, so ``a/t`` and
``x/a/t`` were one place: each was written with the wires of both, and an operator with no
wire was written with those of an operator of its name at the top level. A component was
found by its bare name (palette and ``external_tox`` components) or refused when two had
the same two last names. In a ``.tox`` named ``shape`` a wire from the component ``shape``
lost its first name (``out1``). All of it was built with SUCCESS or refused by the build
alone. Every wire is now kept by its whole path below the project.

Everything but the last test runs without a knowledge base.
"""
import asyncio
import copy
import json
import logging
import random
import re
import sys
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
for _p in (str(_REPO_ROOT), str(_REPO_ROOT / "MCP" / "server_core")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import bootstrap  # noqa: E402
bootstrap.setup()

from core import input_limits, op_names, wires  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402

BOTH = pytest.mark.parametrize("mode", ["toe", "tox"])


def _op(name, kind="null", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, ops, conns=(), **kw):
    return {"name": name, "type": "base", "family": "COMP", "operators": list(ops),
            "connections": [{"from": a, "to": b} for a, b in conns], **kw}


def _top(ops, conns=()):
    return {"operators": list(ops), "connections": [{"from": a, "to": b} for a, b in conns]}


def _box(name):
    """A component with one Out op."""
    return _comp(name, [_op("g", "noise"), _op("out1", "out")], [("g", "out1")])


def _through(name):
    """A component with one In op and one Out op."""
    return _comp(name, [_op("in1", "in"), _op("out1", "out")], [("in1", "out1")])


def _write(folder, design, mode, name="p"):
    """The folder of files the build writes (nothing is collapsed)."""
    logging.disable(logging.CRITICAL)
    try:
        if mode == "tox":
            b = ToxBuilder(str(folder), verbose=False)
            b._collapse_tox = lambda n: None
            b.build_tox(copy.deepcopy(design), name)
        else:
            b = bridge.ToeBuilderBridge(folder, verbose=False)
            b._collapse = lambda n: None
            b.build_from_design(copy.deepcopy(design), name)
    finally:
        logging.disable(logging.NOTSET)
    return b.project_dir / (op_names.legal_name(name) if mode == "tox" else "project1")


def _wires(root):
    """{operator: [(input or In op, source)]} of every wire in the files, as written."""
    out = {}
    for f in sorted(root.rglob("*.n")):
        block = re.search(r"\ninputs\n\{\n(.*?)\n\}", f.read_text(encoding="utf-8"), re.S)
        if block:
            rows = [line.split("\t") for line in block[1].splitlines()]
            out[f.relative_to(root).as_posix()[:-2]] = [(int(n), src) for n, src in rows]
    for f in sorted(root.rglob("*.network")):
        rows = re.findall(r"^\d+ \t([^\n]*)\n\t([^\n]*)", f.read_text(encoding="utf-8"), re.M)
        if rows:
            out[f.relative_to(root).as_posix()[:-len(".network")]] = [(i, s) for s, i in rows]
    return out


def _rules(design):
    return wires.design_wire_problems(copy.deepcopy(design), None, input_limits.limits_for_node)


# what is asked: (project name, design, {operator: its wires}), the wires inside a _box or a
# _through left out
CASES = {
    "the project is named like a component": (
        "shape", _top([_box("shape"), _op("t")], [("shape", "t")]),
        {"t": [(0, "shape/out1")]}),
    "... and the wire names the Out op": (
        "shape", _top([_box("shape"), _op("t")], [("shape/out1", "t")]),
        {"t": [(0, "shape/out1")]}),
    "a component is named project1": (
        "p", _top([_box("project1"), _op("t")], [("project1", "t")]),
        {"t": [(0, "project1/out1")]}),
    "the project is named like a component a level down": (
        "shape", _top([_comp("x", [_box("shape"), _op("t")], [("shape", "t")])]),
        {"x/t": [(0, "shape/out1")]}),
    "the project, a component and one inside it have one name": (
        "x", _top([_comp("x", [_box("x"), _op("t")], [("x", "t")])]),
        {"x/t": [(0, "x/out1")]}),
    "the project is named like a component wired into another": (
        "b", _top([_box("b"), _through("d"), _op("t")], [("b", "d"), ("d", "t")]),
        {"d": [("in1", "b/out1")], "t": [(0, "d/out1")]}),
    "b at the top level, and b in x": (         # the project was named "x/b": refused, 271
        "p", _top([_box("b"), _op("t"), _comp("x", [_box("b"), _op("t")], [("b", "t")])],
                  [("b", "t")]),
        {"t": [(0, "b/out1")], "x/t": [(0, "b/out1")]}),
    "b in a, and b in x/a": (
        "p", _top([_comp("a", [_box("b"), _op("t")], [("b", "t")]),
                   _comp("x", [_comp("a", [_through("b"), _op("n", "noise"), _op("t")],
                                     [("n", "b"), ("b", "t")])])]),
        {"a/t": [(0, "b/out1")], "x/a/t": [(0, "b/out1")], "x/a/b": [("in1", "n")]}),
    "both b wired from the top level's list": (
        "p", _top([_comp("a", [_box("b"), _op("t")]),
                   _comp("x", [_comp("a", [_box("b"), _op("t")])])],
                  [("a/b", "a/t"), ("x/a/b", "x/a/t")]),
        {"a/t": [(0, "b/out1")], "x/a/t": [(0, "b/out1")]}),
    "a/t and x/a/t have a source each": (
        "p", _top([_comp("a", [_op("n", "noise"), _op("t", "composite")], [("n", "t")]),
                   _comp("x", [_comp("a", [_op("m", "noise"), _op("t", "composite")],
                                     [("m", "t")])])]),
        {"a/t": [(0, "n")], "x/a/t": [(0, "m")]}),
    "a/t has a wire, x/a/t has none": (
        "p", _top([_comp("a", [_op("n", "noise"), _op("t")], [("n", "t")]),
                   _comp("x", [_comp("a", [_op("n", "noise"), _op("t")])])]),
        {"a/t": [(0, "n")]}),
    "t has a wire, a/t has none": (
        "p", _top([_op("n", "noise"), _op("t"), _comp("a", [_op("t")])], [("n", "t")]),
        {"t": [(0, "n")]}),
    "wires into two components of one name": (
        "p", _top([_comp("a", [_op("n", "noise"), _through("b")], [("n", "b")]),
                   _comp("x", [_comp("a", [_op("m", "noise"), _through("b")],
                                     [("m", "b/in1")])])]),
        {"a/b": [("in1", "n")], "x/a/b": [("in1", "m")]}),
    "an In op with a wire of its own, two levels down": (
        "p", _top([_comp("x", [_op("n", "noise"),
                               _comp("a", [_op("m", "noise"), _op("in1", "in")], [("m", "in1")])],
                         [("n", "a")])]),
        {"x/a": [("in1", "n")], "x/a/in1": [(0, "m")]}),
    "a source on its own level by way of the level above": (
        "a", _top([_comp("a", [_op("n", "noise"), _comp("a", [_op("n", "noise"), _op("t")],
                                                      [("../a/n", "t")])])]),
        {"a/a/t": [(0, "n")]}),
}


@BOTH
@pytest.mark.parametrize("label", CASES)
def test_a_wire_is_written_for_the_operators_of_its_own_level(tmp_path, mode, label):
    name, design, expected = CASES[label]
    assert _rules(design) == []
    got = _wires(_write(tmp_path, design, mode, name))
    inside = {k: v for k, v in got.items()
              if k.endswith("/out1") and v in ([(0, "g")], [(0, "in1")])}
    assert {k: v for k, v in got.items() if k not in inside} == expected


@BOTH
def test_a_wire_does_not_reach_a_component_of_another_level(tmp_path, mode):
    """``b`` is in ``a`` only: a wire from ``b`` at the top level names nothing there."""
    design = _top([_comp("a", [_box("b")]), _op("t")], [("b", "t")])
    with pytest.raises(ValueError, match="the source 'b' names no operator at the top level"):
        _write(tmp_path, design, mode)


@BOTH
def test_a_source_above_the_operator_is_refused(tmp_path, mode):
    """This file pinned the row ``0 ../n`` as right; TouchDesigner drops that wire (read in
    2025.33550, ticket 204)."""
    design = _top([_comp("a", [_op("n", "noise"), _comp("a", [_op("t")], [("../n", "t")])])])
    with pytest.raises(ValueError, match="starts above component 'a/a'"):
        _write(tmp_path, design, mode)


@BOTH
def test_a_refusal_names_the_whole_way_down(tmp_path, mode):
    design = _top([_comp("a", [_op("t")]), _comp("x", [_comp("a", [_op("t")], [("n", "t")])])])
    with pytest.raises(ValueError, match="names no operator inside 'x/a'"):
        _write(tmp_path, design, mode)


@BOTH
def test_a_conversion_operator_reads_the_component_of_its_own_level(tmp_path, monkeypatch, mode):
    """The source parameter a wire sets goes the same way (ticket 168)."""
    if not (_REPO_ROOT / "KB" / "operators.json").exists():     # the names of parameters
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)

    def level(comp):
        return [_comp(comp, [_op("g", "box", "SOP"), _op("out1", "out", "SOP")], [("g", "out1")]),
                _op("c", "sopto", "CHOP")]
    design = _top([_comp("a", level("b"), [("b", "c")]),
                   _comp("x", [_comp("a", level("b") + level("a")[:1], [("a", "c")])])])
    root = _write(tmp_path, design, mode, "a")
    for path, source in (("a/c", "b/out1"), ("x/a/c", "a/out1")):
        text = (root / f"{path}.parm").read_text(encoding="utf-8")
        assert f"op('{source}')" in text, (path, text)


# ---------------------------------------------------------------------------
# Components whose inside is in another file
# ---------------------------------------------------------------------------

def _registered(key):
    return {"source": "project", "tox_path": f"tox/{key}.tox", "wrapper": False,
            "inner_type": "COMP:base",
            "inputs": [{"index": i, "in_op": f"{key}In{i}", "family": "TOP"} for i in range(2)],
            "outputs": [{"index": 0, "out_op": f"{key}Out", "family": "TOP"}]}


@pytest.fixture(params=["palette", "external_tox"])
def loaded(request, monkeypatch, tmp_path):
    """``loaded("f", "one")``: a component ``f`` whose inside is the file ``one``, with the
    In ops oneIn0 and oneIn1 and the Out op oneOut."""
    registry = {"components": {k: _registered(k) for k in ("one", "two")}}
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: registry)

    def manifest(path):
        key = Path(path).stem
        return {"manifest": {
            "inputs": [{"name": f"{key}In{i}", "op_type": "TOP:in"} for i in range(2)],
            "outputs": [{"name": f"{key}Out", "op_type": "TOP:out"}], "families": {},
            "operator_count": 4, "connection_count": 0, "interface_path": f"/{key}",
            "wrapper": False, "summary": ""}, "inner_type": "COMP:base", "subcompname": None}
    monkeypatch.setattr(bridge, "_load_external_manifest", manifest)
    files = tmp_path / "files"
    files.mkdir()
    for key in ("one", "two"):
        (files / f"{key}.tox").write_text("stub", encoding="utf-8")

    def make(name, key):
        if request.param == "palette":
            return {"name": name, "palette": key}
        return _op(name, "base", "COMP", external_tox=(files / f"{key}.tox").as_posix())
    return make


def _loaded_cases(f):
    def level(source, key):
        return [_op(source, "noise"), f("f", key), _op("t")]

    def conns(source, key, n):     # the In op by name: the order in a file is not known
        return [{"from": source, "to": f"f/{key}In{n}"}, {"from": "f", "to": "t"}]

    def comp(name, source, key, n, **kw):
        return dict(_comp(name, level(source, key), **kw), connections=conns(source, key, n))

    def rows(at, source, key, n):
        return {f"{at}f": [(f"{key}In{n}", source)], f"{at}t": [(0, f"f/{key}Out")]}

    return {
        "in a and in c": (
            "p", _top([comp("a", "n", "one", 0), comp("c", "m", "two", 1)]),
            {**rows("a/", "n", "one", 0), **rows("c/", "m", "two", 1)}),
        "in a and in x/a": (
            "p", _top([comp("a", "n", "one", 1), _comp("x", [comp("a", "m", "two", 0)])]),
            {**rows("a/", "n", "one", 1), **rows("x/a/", "m", "two", 0)}),
        "at the top level and in a": (
            "p", dict(_top(level("n", "one") + [comp("a", "m", "two", 0)]),
                      connections=conns("n", "one", 1)),
            {**rows("", "n", "one", 1), **rows("a/", "m", "two", 0)}),
        "in a, listed under containers": (
            "p", {"operators": [], "containers": [comp("a", "n", "one", 0),
                                                  comp("c", "m", "two", 1)]},
            {**rows("a/", "n", "one", 0), **rows("c/", "m", "two", 1)}),
        "named like the project": (
            "f", dict(_top(level("n", "one")), connections=conns("n", "one", 0)),
            rows("", "n", "one", 0)),
    }


@BOTH
@pytest.mark.parametrize("label", list(_loaded_cases(lambda *a: {})))
def test_a_loaded_component_is_the_one_of_its_own_level(tmp_path, loaded, mode, label):
    name, design, expected = _loaded_cases(loaded)[label]
    assert _wires(_write(tmp_path / "out", design, mode, name)) == expected


@BOTH
def test_an_operator_of_a_loaded_components_name_is_an_operator(tmp_path, loaded, mode):
    """``f`` in ``x/a`` is a Noise TOP, ``f`` in ``a`` a component: a wire from the first
    keeps its name."""
    design = _top([_comp("a", [loaded("f", "one"), _op("t")], [("f", "t")]),
                   _comp("x", [_comp("a", [_op("f", "noise"), _op("t")], [("f", "t")])])])
    assert _wires(_write(tmp_path / "out", design, mode)) == {
        "a/t": [(0, "f/oneOut")], "x/a/t": [(0, "f")]}


@BOTH
def test_the_advice_of_a_refusal_can_be_written_where_the_wire_is(tmp_path, loaded, mode):
    """The source is named by its whole path; what to write instead is a source of that
    level, and the build takes it."""
    def design(source):
        return _top([_comp("x", [_comp("a", [loaded("f", "one"), _op("t")], [(source, "t")])])])
    with pytest.raises(ValueError, match="component 'x/a/f'") as said:
        _write(tmp_path / "out", design("f/nosuch"), mode)
    advice = re.search(r'Use "from": "([^"]*)"', str(said.value))[1]
    assert _wires(_write(tmp_path / "out2", design(advice), mode)) == {
        "x/a/t": [(0, "f/oneOut")]}


@BOTH
def test_an_input_number_goes_to_the_palette_component_of_its_own_level(tmp_path, monkeypatch,
                                                                        mode):
    """Refused before: "cannot tell which component that is"."""
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: {
        "components": {k: _registered(k) for k in ("one", "two")}})

    def comp(name, key, n):
        return dict(_comp(name, [_op("n", "noise"), {"name": "f", "palette": key}]),
                    connections=[{"from": "n", "to": "f", "to_input": n}])
    design = _top([comp("a", "one", 0), _comp("x", [comp("a", "two", 1)])])
    assert _wires(_write(tmp_path, design, mode)) == {
        "a/f": [("oneIn0", "n")], "x/a/f": [("twoIn1", "n")]}


@BOTH
@pytest.mark.parametrize("loaded", ["external_tox"], indirect=True)
def test_a_refused_input_number_names_the_in_ops_of_its_own_level(tmp_path, loaded, mode):
    """The connector order of an external_tox component is not known, so a number is refused
    with its In ops by name: those of this ``f``, not of the first one in the design."""
    level = dict(_comp("a", [_op("n", "noise"), loaded("f", "two")]),
                 connections=[{"from": "n", "to": "f", "to_input": 1}])
    design = _top([_comp("a", [loaded("f", "one")]), _comp("x", [level])])
    with pytest.raises(ValueError) as said:
        _write(tmp_path / "out", design, mode)
    assert "twoIn0" in str(said.value) and "oneIn" not in str(said.value)


@BOTH
@pytest.mark.parametrize("deep", [False, True], ids=["top level", "in a component"])
def test_an_unknown_palette_name_is_refused_with_the_operators_name(tmp_path, monkeypatch, mode,
                                                                    deep):
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: {"components": {}})
    ops = [{"name": "f", "palette": "nosuch"}]
    with pytest.raises(ValueError, match="Unknown palette component 'nosuch' on 'f'"):
        _write(tmp_path, _top([_comp("a", ops)] if deep else ops), mode)


# ---------------------------------------------------------------------------
# The "parent" form (core/parent_form.py: read the same way for a .toe and a .tox)
# ---------------------------------------------------------------------------

@BOTH
@pytest.mark.parametrize("name", ["p", "a", "t"])
def test_the_parent_form_is_wired_in_the_top_level_list(tmp_path, name, mode):
    ops = [_op("a", "base", "COMP"), _op("n", "noise", parent="a"),
           _op("t", parent="a"), _op("u", parent="a"), _comp("c", [_op("t")])]
    got = _wires(_write(tmp_path, _top(ops, [("n", "t"), ("a/n", "a/u")]), mode, name))
    assert got == {"a/t": [(0, "n")], "a/u": [(0, "n")]}


@BOTH
def test_a_component_with_an_inside_in_the_parent_form(tmp_path, loaded, mode):
    """``c`` is written in ``a`` and listed at the top level: the wires inside it, at any
    depth, find their operators, and those of the ``c`` in ``b`` stay there."""
    inner = _comp("d", [_op("n", "noise"), loaded("f", "one"), _op("t"), _op("u")],
                  [("n", "f/oneIn0"), ("f", "t")])
    design = _top([_op("a", "base", "COMP"), _op("n", "noise", parent="a"),
                   dict(_comp("c", [_op("in1", "in"), _op("t"), inner], [("in1", "t")]), parent="a"),
                   _comp("b", [_comp("c", [_op("n", "noise"), _op("t")], [("n", "t")])])],
                  [("n", "c")])
    assert _rules(design) == []
    assert _wires(_write(tmp_path / "out", design, mode)) == {
        "a/c": [("in1", "n")], "a/c/t": [(0, "in1")], "b/c/t": [(0, "n")],
        "a/c/d/f": [("oneIn0", "n")], "a/c/d/t": [(0, "f/oneOut")]}


@BOTH
def test_a_loaded_component_in_the_parent_form(tmp_path, loaded, mode):
    ops = [_op("a", "base", "COMP"), _op("n", "noise", parent="a"),
           dict(loaded("f", "one"), parent="a"), _op("t", parent="a")]
    design = _top(ops)
    design["connections"] = [{"from": "n", "to": "f/oneIn1"}, {"from": "f", "to": "t"}]
    assert _wires(_write(tmp_path / "out", design, mode)) == {
        "a/f": [("oneIn1", "n")], "a/t": [(0, "f/oneOut")]}


# ---------------------------------------------------------------------------
# At random: few names, many levels
# ---------------------------------------------------------------------------

def _level(rnd, depth):
    """(operators, connections, {operator: its wires}) of one level: up to three
    components, each with one Out op fed by a noise, and Null TOPs, all of them named from
    the same few names."""
    names = rnd.sample("abct", rnd.randint(2, 4))
    ops, expected, sources = [], {}, []
    for n in names:
        if depth and rnd.random() < 0.6:
            inner, conns, below = _level(rnd, depth - 1)
            ops.append(_comp(n, inner + [_op("out1", "out")], conns + [("noise1", "out1")]))
            expected.update({f"{n}/{k}": v for k, v in below.items()})
            expected[f"{n}/out1"] = [(0, "noise1")]
            sources.append((n, f"{n}/out1"))
        else:
            ops.append(_op(n))
            sources.append((n, n))
    ops.append(_op("noise1", "noise"))
    sources.append(("noise1", "noise1"))
    conns = []
    for target in [o["name"] for o in ops if o["type"] == "null"]:
        wired, written = rnd.choice(sources)
        if wired != target and rnd.random() < 0.7:
            conns.append((rnd.choice([wired, written]) if written != wired else wired, target))
            expected[target] = [(0, written)]
    rnd.shuffle(ops)
    return ops, conns, expected


@pytest.mark.parametrize("seed", range(6))
def test_random_designs_of_few_names_are_wired_level_by_level(tmp_path, seed):
    rnd = random.Random(seed)
    for i in range(4):
        ops, conns, expected = _level(rnd, 3)
        design, name = _top(ops, conns), rnd.choice("abct")
        assert _rules(design) == []
        for mode in ("toe", "tox"):
            got = _wires(_write(tmp_path / f"{mode}{i}", design, mode, name))
            assert got == expected, (mode, name, json.dumps(design))


# ---------------------------------------------------------------------------
# Both tools
# ---------------------------------------------------------------------------

@pytest.mark.requires_kb
def test_td_validate_calls_these_designs_valid(server):
    for label, (_name, design, _) in CASES.items():
        verdict = json.loads(asyncio.run(server.call_tool(
            "td_validate", {"network": copy.deepcopy(design)}))[0].text)
        assert verdict["valid"] is True, (label, verdict.get("errors"))
