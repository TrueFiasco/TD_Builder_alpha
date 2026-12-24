"""Two components of one name in two parents of the ``"parent"`` form (ticket 284).

HERMETIC: td_validate and td_build_project as the server runs them, on a registry of a few
operator types and a registry of two palette components; the built files are read from
the folders the builders write. No KB, no model, no TouchDesigner.

WHY. Ticket 235 kept the wires of an ordinary operator of the form in its own parent. A
component the design defines, written once in ``p`` and once in ``q`` under one name, still
shared one set of wires on ``main`` (``48ada05f``): its wires into the components were kept
by the bare name, and both tools refused the design with "In op 'in1' of 'm' is wired 2
times ('p/n' -> 'p/m/in1', 'q/n' -> 'q/m/in1')". Each ``m`` is a component of its own, with
one wire into its own ``in1``: that is what both tools must say and both builds must write,
for a component the design lists the inside of and for a palette component. A component
with an ``external_tox`` is read from its file when a wire goes into it, and this test has
no such file: for it, the wires out of each ``m`` are asked, which need none.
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
from core.format_converter import FormatConverter  # noqa: E402
from meta_agentic.execution import toe_builder_bridge  # noqa: E402
from meta_agentic.execution.toe_builder_bridge import ToeBuilderBridge  # noqa: E402
from meta_agentic.execution.tox_builder import ToxBuilder  # noqa: E402
from validation.pipeline import ValidationPipeline  # noqa: E402


class _Registry:
    """A few operator types; every parameter is known."""
    KNOWN = {("TOP", t) for t in ("noise", "ramp", "null", "in", "out")} | {("COMP", "base")}

    def validate_operator_type(self, family, type_name):
        return (family.value, type_name) in self.KNOWN

    def get_parameters(self, family, type_name):
        return []

    def has_parameter(self, family, type_name, name):
        return True

    def get_operator(self, family, type_name):
        return types.SimpleNamespace(current_name=lambda name: None)

    def get_operators_by_family(self, family):
        return []


def _palette(ins, outs):
    return {"source": "project", "tox_path": "tox/x.tox", "wrapper": False,
            "inner_type": "COMP:base",
            "inputs": [{"index": i, "in_op": n, "family": "TOP"} for i, n in enumerate(ins)],
            "outputs": [{"index": i, "out_op": n, "family": "TOP"} for i, n in enumerate(outs)],
            "harvest": {"method": "live"}}


PALETTE = {"components": {"one": _palette(["in1"], ["out1"]),
                          "two": _palette(["in1", "in2"], ["out1", "out2"])}, "skipped": []}


class _Tools:
    """Both tools as the server runs them, on the small registries."""

    def __init__(self, monkeypatch, out_dir):
        registry = _Registry()
        monkeypatch.setattr(toe_builder_bridge, "_load_palette_components", lambda: PALETTE)
        monkeypatch.setattr(srv, "UNIFIED_SYSTEM_ENABLED", True)
        monkeypatch.setattr(srv, "_converter", FormatConverter(
            registry=registry, component_registry=lambda: PALETTE))
        monkeypatch.setattr(srv, "_validator", ValidationPipeline(registry=registry))

        def placeholder(ext):
            def collapse(self, name):
                path = Path(self.output_dir) / f"{name}.{ext}"
                path.write_bytes(b"placeholder for a collapsed file " * 4)
                return path
            return collapse
        monkeypatch.setattr(ToxBuilder, "_collapse_tox", placeholder("tox"))
        monkeypatch.setattr(ToeBuilderBridge, "_collapse", placeholder("toe"))
        self.out_dir = out_dir

    def _ask(self, tool, **arguments):
        return json.loads(asyncio.run(srv._dispatch_tool(tool, arguments))[0].text)

    def errors(self, design):
        answer = self._ask("td_validate", network=copy.deepcopy(design))
        assert answer["valid"] is (not answer["errors"])
        return [e["message"] for e in answer["errors"]]

    def build(self, design, mode):
        """(the build's answer, {path below the root: [the sources wired into it]})."""
        out = self.out_dir / mode
        answer = self._ask("td_build_project", network_design=copy.deepcopy(design),
                           project_name="p", output_dir=str(out), mode=mode)
        return answer, _wires_written(out, mode)


def _wires_written(out, mode):
    """{path: [sources]}: an operator's inputs from its .n file, a component's from the
    compinputs of its .network file."""
    root = next(out.rglob("p.toe.dir/project1" if mode == "toe" else "p.tox.dir/p"), None)
    found = {}
    if root is None:
        return found
    for f in sorted(root.rglob("*.n")):
        block = re.search(r"inputs\n\{\n(.*?)\}", f.read_text(encoding="utf-8"), re.S)
        found[f.relative_to(root).as_posix()[:-2]] = [
            line.split("\t", 1)[1] for line in block.group(1).strip().splitlines()] if block else []
    for f in sorted(root.rglob("*.network")):
        block = re.search(r"compinputs\n\{\n(.*?)\}", f.read_text(encoding="utf-8"), re.S)
        rel = f.relative_to(root).as_posix()[:-len(".network")]
        if block and rel in found:
            found[rel] = [line.split("\t", 1)[1].strip() for line in block.group(1).splitlines()
                          if re.match(r"^\d+ ?\t", line)]
    return found


@pytest.fixture
def tools(monkeypatch, tmp_path):
    return _Tools(monkeypatch, tmp_path)


def _op(name, type_name="null", family="TOP", **more):
    return {"name": name, "type": type_name, "family": family, **more}


def _inside():
    return [_op("in1", "in"), _op("out1", "out", inputs=["in1"])]


# the component m, once in p and once in q: (m in p, m in q)
FORMS = {
    "a component the design lists the inside of": lambda: (
        _op("m", "base", "COMP", parent="p", operators=_inside()),
        _op("m", "base", "COMP", parent="q", operators=_inside())),
    "a palette component": lambda: (
        {"name": "m", "palette": "one", "parent": "p"},
        {"name": "m", "palette": "one", "parent": "q"}),
}
KINDS = pytest.mark.parametrize("mode", ["toe", "tox"])


def _design(form, into="m/in1"):
    """n and m in p and in q, each n wired into its own m; k in p takes m's output."""
    in_p, in_q = FORMS[form]()
    return {"operators": [
        _op("p", "base", "COMP"), _op("q", "base", "COMP"),
        _op("n", "noise", parent="p"), in_p, _op("k", parent="p", inputs=["m/out1"]),
        _op("n", "ramp", parent="q"), in_q],
        "connections": [{"from": "p/n", "to": f"p/{into}"}, {"from": "q/n", "to": f"q/{into}"}]}


@KINDS
@pytest.mark.parametrize("form", list(FORMS))
def test_each_component_gets_the_wire_of_its_own_parent(tools, form, mode):
    design = _design(form)
    assert tools.errors(design) == []
    answer, wires = tools.build(design, mode)
    assert answer["status"] == "SUCCESS", answer
    assert wires["p/m"] == ["n"] and wires["q/m"] == ["n"], wires
    assert wires["p/k"] == ["m/out1"], wires


@KINDS
@pytest.mark.parametrize("form", list(FORMS))
def test_the_two_components_are_wired_by_their_paths_too(tools, form, mode):
    """The same, written "to": "p/m" with the input's number."""
    design = _design(form, into="m")
    for wire in design["connections"]:
        wire["to_input"] = 0
    assert tools.errors(design) == []
    answer, wires = tools.build(design, mode)
    assert answer["status"] == "SUCCESS", answer
    assert wires["p/m"] == ["n"] and wires["q/m"] == ["n"], wires


@KINDS
def test_the_wires_out_of_two_external_tox_components(tools, mode):
    """m with an external_tox in p and in q, each feeding a k of its own parent."""
    design = {"operators": [
        _op("p", "base", "COMP"), _op("q", "base", "COMP"),
        _op("m", "base", "COMP", parent="p", external_tox="tox/m.tox"),
        _op("m", "base", "COMP", parent="q", external_tox="tox/m.tox"),
        _op("k", parent="p", inputs=["m/out1"]), _op("k", parent="q")],
        "connections": [{"from": "q/m/out1", "to": "q/k"}]}
    assert tools.errors(design) == []
    answer, wires = tools.build(design, mode)
    assert answer["status"] == "SUCCESS", answer
    assert wires["p/k"] == ["m/out1"] and wires["q/k"] == ["m/out1"], wires


@KINDS
def test_two_wires_into_one_of_them_are_still_refused(tools, mode):
    """One In op of one component takes one wire: two into p/m/in1 are refused by both
    tools, and the m in q does not count."""
    design = _design("a component the design lists the inside of")
    design["operators"].append(_op("n2", "noise", parent="p"))
    design["connections"].append({"from": "p/n2", "to": "p/m/in1"})
    said = tools.errors(design)
    assert any("in1" in s and "2 times" in s for s in said), said
    answer, _wires = tools.build(design, mode)
    assert answer["status"] != "SUCCESS"


@KINDS
def test_a_palette_with_two_inputs_in_each_parent(tools, mode):
    """Each palette m takes its own two wires, in the order of its In ops."""
    design = {"operators": [
        _op("p", "base", "COMP"), _op("q", "base", "COMP"),
        _op("a", "noise", parent="p"), _op("b", "ramp", parent="p"),
        {"name": "m", "palette": "two", "parent": "p"},
        _op("a", "noise", parent="q"), _op("b", "ramp", parent="q"),
        {"name": "m", "palette": "two", "parent": "q"}],
        "connections": [{"from": "p/a", "to": "p/m/in1"}, {"from": "p/b", "to": "p/m/in2"},
                        {"from": "q/b", "to": "q/m/in1"}, {"from": "q/a", "to": "q/m/in2"}]}
    assert tools.errors(design) == []
    answer, wires = tools.build(design, mode)
    assert answer["status"] == "SUCCESS", answer
    assert wires["p/m"] == ["a", "b"] and wires["q/m"] == ["b", "a"], wires
