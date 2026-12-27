"""Ticket 294: a wire from ``st/out1/out2`` was built, and TouchDesigner has no such wire.

``st`` is a palette component. td_validate read the first name as the component and refused
``out1/out2``, which is none of its Out ops. The build cut at the last slash, found no
component ``st/out1`` and wrote the wire. It did so at the top level only: below it the
shared rules judge the wire. Found on the way: the build never checked an Out op whose wire
goes into a component the design defines, so ``st/nope`` was built there too; and of an
external .tox td_validate said nothing, though its Out ops lie directly inside it whatever
they are called.

Both tools now refuse each in one sentence, before a file is written, and the form that
sentence names is followed here word by word and read in the built file. No KB is needed but
for the last test: the tools run on a registry of a few types and components.
"""
import asyncio
import copy
import json
import re
import sys
import types
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import bootstrap  # noqa: E402
bootstrap.setup()

import mcp_server as srv  # noqa: E402
from core import wires  # noqa: E402
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge as bridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402


class _Registry:
    KNOWN = {("TOP", "noise"), ("TOP", "null"), ("TOP", "in"), ("TOP", "out"),
             ("CHOP", "topto"), ("POP", "topto"), ("SOP", "datto"), ("DAT", "table"),
             ("COMP", "base")}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name.split(":")[-1]) in self.KNOWN

    def get_parameters(self, family, type_name):
        return []

    def has_parameter(self, family, type_name, name):
        return True

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def _registered(ins, outs):
    return {"source": "project", "tox_path": "tox/x.tox", "wrapper": False,
            "inner_type": "COMP:base", "harvest": {"method": "live"},
            "inputs": [{"index": i, "in_op": n, "family": "TOP"} for i, n in enumerate(ins)],
            "outputs": [{"index": i, "out_op": n, "family": "TOP"} for i, n in enumerate(outs)]}


PALETTE = {"components": {"two": _registered(["in1", "in2"], ["out1", "out2"])}, "skipped": []}


@pytest.fixture(autouse=True)
def _no_packing_program(monkeypatch):
    """The packed file is a placeholder: the tests read the folder it is made from."""
    def placeholder(ext):
        def collapse(self, name):
            path = Path(self.output_dir) / f"{name}.{ext}"
            path.write_bytes(b"placeholder for a collapsed file " * 4)
            return path
        return collapse
    monkeypatch.setattr(ToxBuilder, "_collapse_tox", placeholder("tox"))
    monkeypatch.setattr(bridge.ToeBuilderBridge, "_collapse", placeholder("toe"))


@pytest.fixture
def ask(monkeypatch, tmp_path):
    """``ask(design)``: td_validate's error sentences. ``ask(design, mode)``: the build's
    answer and the folder it writes into. A .tox called ``one.tox`` holds in1 and out1, any
    other in1, in2, out1 and out2."""
    registry = _Registry()
    monkeypatch.setattr(bridge, "_load_palette_components", lambda: PALETTE)
    if not (_REPO_ROOT / "KB" / "operators.json").exists():
        monkeypatch.setattr(bridge, "resolve_param_name", lambda kind, family, name: name)
    monkeypatch.setattr(srv, "UNIFIED_SYSTEM_ENABLED", True)
    monkeypatch.setattr(srv, "_converter", FormatConverter(
        registry=registry, component_registry=lambda: PALETTE))
    monkeypatch.setattr(srv, "_validator", ValidationPipeline(registry=registry))

    def manifest(path):
        numbers = (1,) if Path(path).name == "one.tox" else (1, 2)
        return {"manifest": {
            "inputs": [{"name": f"in{i}", "op_type": "TOP:in"} for i in numbers],
            "outputs": [{"name": f"out{i}", "op_type": "TOP:out"} for i in numbers],
            "families": {}, "operator_count": 4, "connection_count": 0,
            "interface_path": "/b", "wrapper": False, "summary": ""},
            "inner_type": "COMP:base", "subcompname": None}
    monkeypatch.setattr(bridge, "_load_external_manifest", manifest)
    for name in ("one", "two"):
        (tmp_path / f"{name}.tox").write_text("stub", encoding="utf-8")
    runs = iter(range(10 ** 6))

    def placed(node):
        """The design with the path of each .tox written out."""
        if isinstance(node, list):
            return [placed(n) for n in node]
        return {k: (tmp_path / v).as_posix() if k == "external_tox" else placed(v)
                for k, v in node.items()} if isinstance(node, dict) else node

    def call(tool, **arguments):
        return json.loads(asyncio.run(srv._dispatch_tool(tool, arguments))[0].text)

    def run(design, mode=None, kind="errors"):
        if mode is None:
            answer = call("td_validate", network=placed(design))
            return [e["message"] for e in answer[kind]]
        folder = tmp_path / f"built{next(runs)}"
        return call("td_build_project", network_design=placed(design), project_name="p",
                    output_dir=str(folder), mode=mode), folder
    run.warnings = lambda design: [] if run(design) else run(design, kind="warnings")
    return run


def _op(name, kind="null", family="TOP", **kw):
    return {"name": name, "type": kind, "family": family, **kw}


def _comp(name, *ops, **kw):
    return _op(name, "base", "COMP", operators=list(ops), **kw)


def _st(kind, tox="two"):
    """The component of every case: from the palette, or from a .tox."""
    return {"name": "st", "palette": "two"} if kind == "palette" else \
        _op("st", "base", "COMP", external_tox=f"{tox}.tox")


KINDS = pytest.mark.parametrize("kind", ["palette", "external_tox"])
PLACES = ["top", "inputs", "component", "two down", "containers", "from above"]


def _at(place, ops, src, dst):
    """The operators and the wire at one place of a design."""
    held = {"operators": ops, "connections": [{"from": src, "to": dst}]}
    if place == "top":
        return held
    if place == "inputs":       # the wire on the target itself
        return {"operators": [dict(o, inputs=[src]) if o["name"] == dst else o for o in ops]}
    if place == "component":
        return {"operators": [_op("box", "base", "COMP", **held)]}
    if place == "two down":
        return {"operators": [_comp("outer", _op("box", "base", "COMP", **held))]}
    if place == "containers":
        return {"operators": [], "containers": [{"name": "box", "type": "base", **held}]}
    return {"operators": [_comp("box", *ops)],
            "connections": [{"from": f"box/{src}", "to": f"box/{dst}"}]}


def _refused(ask, design):
    """The one sentence both tools refuse the design in. No build wrote an operator."""
    said, = ask(design)
    for mode in ("toe", "tox"):
        answer, folder = ask(design, mode)
        # the build adds the wire's place in brackets before the full stop
        assert answer["status"] == "ERROR" and said.rstrip(".") in answer["message"], answer
        assert not list(folder.rglob("*.n")) + list(folder.rglob("*.network"))
    return said


def _rows(folder, name):
    """The sources of the wires into ``name``: its .n's inputs and its .network's rows."""
    return [m for ending in ("n", "network") for f in sorted(folder.rglob(f"{name}.{ending}"))
            for m in re.findall(r"^\d+ ?\t(\S+)$", f.read_text(encoding="utf-8"), re.M)]


def _built(ask, design, name="x"):
    """The sources of the wires into ``name`` in both built files, of a valid design."""
    assert ask(design) == []
    found = []
    for mode in ("toe", "tox"):
        answer, folder = ask(design, mode)
        assert answer["status"] == "SUCCESS", answer
        found.append(_rows(folder, name))
    assert found[0] == found[1]
    return found[0]


def _advice(said, end):
    return re.search(rf'"{end}": "([^"]+)"', said).group(1)


# what the wire goes into: the operators beside ``st``, and the wire's other end
TARGETS = {
    "an operator": ([_op("x")], "x"),
    "a component of the design": ([_comp("x", _op("in1", "in"))], "x"),
    "its In op": ([_comp("x", _op("in1", "in"))], "x/in1"),
    "another palette component": ([{"name": "x", "palette": "two"}], "x/in1"),
    "the component itself": ([], "st/in1"),
}
# each target at the top level, where the build alone wrote the wire, and two at each place
CASES = pytest.mark.parametrize("place,target", [("top", t) for t in TARGETS] + [
    (p, t) for p in PLACES[1:] for t in ("an operator", "its In op")
    if (p, t) != ("inputs", "its In op")] + [("inputs", "a component of the design")])


@CASES
def test_a_source_deeper_than_an_out_op_of_a_palette_component(ask, place, target):
    others, dst = TARGETS[target]
    ops = [_st("palette"), *others]
    said = _refused(ask, _at(place, ops, "st/out1/out2", dst))
    assert "has no out op named 'out1/out2'" in said and "Its out ops: ['out1', 'out2']" in said
    fixed = _advice(said, "from")
    assert fixed == ("box/" if place == "from above" else "") + "st/out1"
    design = _at(place, ops, fixed.removeprefix("box/"), dst)
    assert _built(ask, design, dst.split("/")[0]) == ["st/out1"]


@CASES
def test_a_source_deeper_than_an_out_op_of_an_external_tox(ask, place, target):
    """td_validate does not read the .tox, and needs not to."""
    others, dst = TARGETS[target]
    ops = [_st("external_tox", "one"), *others]
    said = _refused(ask, _at(place, ops, "st/out1/out2", dst))
    assert "names 'out1/out2' in component" in said and "only through one of its own Out ops" in said
    fixed = _advice(said, "from").removeprefix("box/")
    assert fixed == "st"
    assert _built(ask, _at(place, ops, fixed, dst), dst.split("/")[0]) == ["st/out1"]


def test_the_build_names_the_out_ops_when_the_advice_leaves_a_choice(ask):
    ops = [_st("external_tox"), _op("x")]
    fixed = _advice(_refused(ask, _at("top", ops, "st/out1/out2", "x")), "from")
    answer, _ = ask(_at("top", ops, fixed, "x"), "toe")
    assert answer["status"] == "ERROR" and "['out1', 'out2']" in answer["message"]
    fixed = _advice(answer["message"], "from")
    assert _built(ask, _at("top", ops, fixed, "x")) == [fixed] == ["st/out1"]


@KINDS
@pytest.mark.parametrize("source", ["st/sub/out1", "st/out1/out1", "st/out1/out2/out1",
                                    "project1/st/out1/out2", "/project1/st/out1/out2"])
def test_every_longer_path_is_refused(ask, kind, source):
    _refused(ask, _at("top", [_st(kind), _op("x")], source, "x"))


@pytest.mark.parametrize("place,target", [("top", "sub/in1"), ("top", "in1/x/in2")] + [
    (p, "in1/in2") for p in PLACES if p != "inputs"])   # own inputs name no In op
def test_a_target_deeper_than_an_in_op(ask, place, target):
    for kind in ("palette", "external_tox"):
        ops = [_st(kind, "one"), _op("n", "noise")]
        said = _refused(ask, _at(place, ops, "n", f"st/{target}"))
        assert f"'{target}'" in said
        fixed = _advice(said, "to").removeprefix("box/")
        assert _built(ask, _at(place, ops, "n", fixed), "st") == ["n"], kind


@pytest.mark.parametrize("number", [0, 1])
def test_a_number_beside_such_a_target_changes_nothing(ask, number):
    design = _at("top", [_st("external_tox"), _op("n", "noise")], "n", "st/in1/in2")
    design["connections"][0]["to_input"] = number
    assert "names 'in1/in2' in component 'st'" in _refused(ask, design)


@pytest.mark.parametrize("dst", ["x", "x/in1"])
def test_an_out_op_that_is_not_there_into_a_component_of_the_design(ask, dst):
    """Two names, and no check of the build's asked for this target."""
    x = _comp("x", _op("in1", "in"))
    said = _refused(ask, _at("top", [_st("palette"), x], "st/nope", dst))
    assert "has no out op named 'nope'" in said
    # the build alone can read an external .tox; it stops before it writes
    answer, folder = ask(_at("top", [_st("external_tox"), x], "st/nope", dst), "toe")
    assert answer["status"] == "ERROR" and "has no out op named 'nope'" in answer["message"]
    assert not list(folder.rglob("*.n"))
    fixed = _advice(answer["message"], "from")
    assert _built(ask, _at("top", [_st("external_tox"), x], fixed, dst)) == ["st/out1"]


def test_a_conversion_operator_below_a_palette_component(ask):
    """It may read a source above its own list, by its parameter: an Out op there, which the
    registry knows."""
    def design(source):
        x = _op("x", "topto", "CHOP")
        return {"operators": [_st("palette"), _comp("k", x, connections=[
            {"from": source, "to": "x"}])]}
    fixed = _advice(_refused(ask, design("../st/out1/out2")), "from")
    assert fixed == "../st/out1" and ask(design(fixed)) == []
    for mode in ("toe", "tox"):
        answer, folder = ask(design(fixed), mode)
        assert answer["status"] == "SUCCESS", answer
        written, = folder.rglob("x.parm")
        assert "op('../st/out1')" in written.read_text(encoding="utf-8")


def _warned(ask, design):
    """The one warning both tools have for a valid design, and the folders the builds wrote."""
    said, = ask.warnings(design)
    folders = []
    for mode in ("toe", "tox"):
        answer, folder = ask(design, mode)
        assert answer["status"] == "SUCCESS" and answer["warnings"] == [said], answer
        folders.append(folder)
    return said, folders


@pytest.mark.parametrize("place", [*PLACES, "below it"])
def test_a_conversion_operator_reads_an_operator_deep_in_an_external_tox(ask, place):
    """No wire reaches ``st/sub/noise1``, but the build names it in the operator's source
    parameter, and that does. TouchDesigner looks it up when the .tox is loaded: built at
    every level, with one warning."""
    x, source = _op("x", "topto", "CHOP"), "st/sub/noise1"
    if place == "below it":
        source = f"../{source}"
        design = {"operators": [_st("external_tox"), _comp("k", dict(x, inputs=[source]))]}
    else:
        design = _at(place, [_st("external_tox"), x], source, "x")
    said, folders = _warned(ask, design)
    assert "from its \"external_tox\" field" in said and "1 wire(s) were not checked" in said
    assert "st/sub/noise1' -> '" in said
    for folder in folders:
        written, = folder.rglob("x.parm")
        assert f"op('{source}')" in written.read_text(encoding="utf-8")


def test_two_wires_out_of_one_external_tox_are_told_apart(ask):
    """td_validate cannot read the Out ops, and says that of the wire it is true of."""
    design = {"operators": [_st("external_tox"), _op("x", "topto", "CHOP"), _op("y")],
              "connections": [{"from": "st/sub/noise1", "to": "x"}, {"from": "st/out1", "to": "y"}]}
    about_ops, deep = ask.warnings(design)
    assert "'st/out1' -> 'y'" in about_ops and "noise1" not in about_ops
    assert "'st/sub/noise1' -> 'x'" in deep and "out1" not in deep
    answer, _ = ask(design, "toe")
    assert answer["status"] == "SUCCESS" and answer["warnings"] == [deep]


@pytest.mark.parametrize("up", ["", "../"], ids=["beside it", "below it"])
def test_such_a_wire_beside_a_parameter(ask, up):
    """The parameter counts then. Where it names another operator the wire would be lost,
    also for one that has an input of its own (TOP to CHOP takes a CHOP): refused as every
    other one is. Where it names the same operator nothing is."""
    def design(named):
        x = _op("x", "topto", "CHOP", parameters={"top": f"{up}{named}"},
                inputs=[f"{up}st/sub/noise1"])
        return {"operators": [_st("external_tox"), _op("n", "noise"), _comp("k", x) if up else x]}
    for named in ("st/sub/noise2", "n"):
        assert "name two operators" in _refused(ask, design(named))
    _warned(ask, design("st/sub/noise1"))


def test_such_a_wire_into_an_operator_with_several_source_parameters(ask):
    """TOP to POP (ticket 286) reads ``input0top``, ``input1top`` ...: the wire sets the first.
    One from the operator another of them names is that source, and does not set the first."""
    def design(**named):
        return {"operators": [_st("external_tox"), _op("n", "noise"), _op(
            "x", "topto", "POP", parameters=named, inputs=["st/sub/noise1"])]}
    assert "name two operators" in _refused(ask, design(input0top="n"))
    for named, first in (({}, True), ({"input1top": "n"}, True), ({"input1top": "st/sub/noise1"}, False)):
        _, folders = _warned(ask, design(**named))
        for folder in folders:
            text = "".join(f.read_text(encoding="utf-8") for f in folder.rglob("x.parm"))
            assert ("input0top" in text) is first and ("op('st/sub/noise1')" in text) is first


@pytest.mark.parametrize("named", ["st/sub/table2", "n"])
def test_such_a_wire_beside_the_points_of_a_dat_to_sop(ask, named):
    """It has an input of its own, and its source parameter is not called by a family. The
    type is a full token: without a knowledge base `datto` alone is read as a CHOP."""
    assert "name two operators" in _refused(ask, {"operators": [
        _st("external_tox"), _op("n", "table", "DAT"),
        _op("x", "SOP:datto", "SOP", parameters={"pointsdat": named}, inputs=["st/sub/table1"])]})


@KINDS
@pytest.mark.parametrize("place", PLACES)
def test_an_own_out_op_is_built_as_before(ask, kind, place):
    ops = [_st(kind), _op("x")]
    assert _built(ask, _at(place, ops, "st/out2", "x")) == ["st/out2"]
    if kind == "palette":       # the order of its Out ops is known
        assert _built(ask, _at(place, ops, "st", "x")) == ["st/out1"]


def test_one_name_in_two_parents_keeps_its_own_out_ops(ask, monkeypatch):
    """The "parent" form of a .tox: another component of the same name has other Out ops."""
    monkeypatch.setitem(PALETTE["components"], "other", _registered([], ["left"]))
    ops = [_comp("p"), _comp("q"), dict(_st("palette"), parent="p"),
           {"name": "st", "palette": "other", "parent": "q"},
           _op("x", parent="p"), _op("y", parent="q")]
    design = {"operators": ops, "connections": [{"from": "p/st", "to": "p/x"},
                                                {"from": "q/st", "to": "q/y"}]}
    before = [ask(design), ask(design, "tox")[0]["status"]]
    assert before == [[], "SUCCESS"]


def test_where_a_components_name_ends():
    loaded = {"st": 1, "k/st": 1}
    for path, found in (("st", ("st", "")), ("st/out1", ("st", "out1")),
                        ("st/out1/out2", ("st", "out1/out2")), ("k/st/a/b", ("k/st", "a/b")),
                        ("k/x", (None, "")), ("stage/out1", (None, "")), ("", (None, ""))):
        assert wires.loaded_end(path, loaded) == found


@pytest.mark.requires_kb
def test_the_design_of_the_ticket_with_the_component_that_ships(server, tmp_path):
    design = _at("top", [{"name": "st", "palette": "stoner"}, _op("null1")],
                 "st/out1/out2", "null1")

    def call(tool, **arguments):
        return json.loads(asyncio.run(server._dispatch_tool(tool, arguments))[0].text)
    said, = [e["message"] for e in call("td_validate", network=design)["errors"]]
    build = {"project_name": "p", "output_dir": str(tmp_path / "out"), "mode": "toe"}
    answer = call("td_build_project", network_design=copy.deepcopy(design), **build)
    assert answer["status"] == "ERROR" and said.rstrip(".") in answer["message"]
    assert not list(tmp_path.rglob("*.n"))
    design["connections"][0]["from"] = _advice(said, "from")
    assert call("td_build_project", network_design=design, **build)["status"] == "SUCCESS"
    assert _rows(tmp_path, "null1") == ["st/out1"]
