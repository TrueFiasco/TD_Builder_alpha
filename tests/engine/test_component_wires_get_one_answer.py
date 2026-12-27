"""Tickets 170 and 171: a wire at a component gets one answer from both tools.

Ticket 170. Four kinds of wire were valid in ``td_validate`` and then stopped the build:

    fx/out1 -> fx                   a component's own Out op wired back into it
    aa -> b in the list of c        a name the component does not have (ticket 157 did
                                    this one; below it: a target under an ordinary
                                    operator that is none of its inputs, "b/zzz")
    n -> fx/in1, written twice      in the list, or once there and once as "inputs"
    n -> fx/sub/in1, "to_input": 0  the number kept the path from being checked

The rules both tools read (``core/wires.py``) now say each of them, so the build says the
same sentence before it writes a file.

Ticket 171. The other way round: ``td_validate`` refused a top-level operator whose
``"inputs"`` name a component's Out op (``["k/out1"]``) or a helper DAT the build docks to
a GLSL operator (``["g_pixel"]``), and the build wrote both. A name that is neither is
refused as before, with its place.

The last part asks the same of a palette component's wires (follow-up of tickets 170 and
173): ``td_validate`` judged those of the design's own list only, so inside a component a
wire the build refuses was valid.

No KB is needed: ``td_validate`` runs on a registry of a few operator types, and the
collapse step of a build, which needs TouchDesigner's file tool, is a placeholder file.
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
    KNOWN = {("TOP", "noise"), ("TOP", "null"), ("TOP", "composite"), ("TOP", "glsl"),
             ("TOP", "in"), ("TOP", "out"), ("DAT", "text"), ("DAT", "select"),
             ("COMP", "base")}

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


def _palette(ins, outs, live=False):
    """A palette component as the tools read the registry of them. ``live``: harvested from
    a running TouchDesigner, so the order of its In and Out ops is the connectors' order."""
    return {"source": "project", "tox_path": "tox/x.tox", "wrapper": False,
            "inner_type": "COMP:base",
            "inputs": [{"index": i, "in_op": n, "family": "TOP"} for i, n in enumerate(ins)],
            "outputs": [{"index": i, "out_op": n, "family": "TOP"} for i, n in enumerate(outs)],
            "harvest": {"method": "live" if live else "offline_manifest"}}


PALETTE = {"components": {
    "one": _palette(["in1"], ["out1"]),
    "two": _palette(["in1", "in2"], ["out1", "out2"], live=True),
    "pair": _palette(["in1", "in2"], ["out1", "out2"]),     # which is which: not known
    "blind": _palette([], []),
}, "skipped": []}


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
        """[(message, location)] of td_validate's errors."""
        answer = self._ask("td_validate", network=copy.deepcopy(design))
        assert answer["valid"] is (not answer["errors"])
        return [(e["message"], e.get("location")) for e in answer["errors"]]

    def build(self, design, mode="toe"):
        return self._ask("td_build_project", network_design=copy.deepcopy(design),
                         project_name="p", output_dir=str(self.out_dir / mode), mode=mode)


@pytest.fixture
def tools(monkeypatch, tmp_path):
    return _Tools(monkeypatch, tmp_path)


def _op(name, type_name="null", family="TOP", **more):
    return {"name": name, "type": type_name, "family": family, **more}


def _comp(name, *ops, **more):
    return _op(name, "base", "COMP", operators=list(ops), **more)


def _wire(src, dst, **more):
    return {"from": src, "to": dst, **more}


def _fx(**more):
    """A component with one In op, one Out op and a component inside it."""
    return _comp("fx", _op("in1", "in"), _op("out1", "out"),
                 _comp("sub", _op("in1", "in"), _op("out1", "out")), **more)


def _at(level, ops, conns=()):
    """The operators and wires at the top level, or one or two components down."""
    design = {"operators": ops, "connections": list(conns)}
    for name in ("box", "outer")[:level]:
        design = {"operators": [_op(name, "base", "COMP", **design)]}
    return design


def _both_refuse(tools, design, words):
    """td_validate's one sentence, which both builds say too."""
    ((message, _location),) = tools.errors(design)
    for word in words:
        assert word in message, message
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "ERROR" and message in answer["message"], answer["message"]
    return message


LEVELS = pytest.mark.parametrize("level", [0, 1, 2])


# ---------------------------------------------------------------------------
# Ticket 170: the kinds the build said alone
# ---------------------------------------------------------------------------
@LEVELS
@pytest.mark.parametrize("wire", [
    _wire("fx/out1", "fx"), _wire("fx/out1", "fx", to_input=0),
    _wire("fx", "fx/in1"), _wire("fx", "fx")])
def test_a_component_wired_into_itself(tools, level, wire):
    _both_refuse(tools, _at(level, [_op("n", "noise"), _fx()], [wire]),
                 [f"'{wire['from']}' -> 'fx", "into itself"])


def test_both_faults_of_such_a_wire_are_said(tools):
    """Its source is no Out op, and with the source put right it still goes back in."""
    errors = tools.errors(_at(0, [_fx()], [_wire("fx/sub/out1", "fx")]))
    assert len(errors) == 2 and "into itself" in errors[1][0]
    assert "leaves a component only through one of its Out ops" in errors[0][0]


@LEVELS
def test_an_own_out_op_as_an_input_of_the_component(tools, level):
    _both_refuse(tools, _at(level, [_fx(inputs=["fx/out1"])]), ["'fx/out1' -> 'fx'", "into itself"])


@LEVELS
@pytest.mark.parametrize("fx,wires", [
    (_fx(), [_wire("n", "fx/in1")] * 2),
    (_fx(inputs=[{"src": "n", "index": 0}]), [_wire("n", "fx/in1")]),
    (_fx(), [_wire("n", "fx/in1"), _wire("n", "fx", to_input=0)]),
], ids=["twice in the list", "in the list and as inputs", "named and numbered"])
def test_one_wire_into_an_in_op_written_twice(tools, level, fx, wires):
    message = _both_refuse(tools, _at(level, [_op("n", "noise"), fx], wires),
                           ["In op 'in1' of", "wired 2 times", "remove one"])
    assert "'n' -> 'fx" in message


@LEVELS
@pytest.mark.parametrize("number", [0, 1])
def test_a_number_does_not_let_a_wire_reach_two_components_down(tools, level, number):
    """The sentence is the one the wire gets without a number."""
    ops = [_op("n", "noise"), _fx()]
    numbered = _both_refuse(tools, _at(level, ops, [_wire("n", "fx/sub/in1", to_input=number)]),
                            ["'n' -> 'fx/sub/in1' reaches inside component", "'in1'"])
    ((plain, _location),) = tools.errors(_at(level, ops, [_wire("n", "fx/sub/in1")]))
    assert numbered == plain


@pytest.mark.parametrize("level", [1, 2])
@pytest.mark.parametrize("wire,end,lost", [
    (_wire("aa", "b"), "source", "aa"),
    (_wire("a", "bb"), "target", "bb"),
    (_wire("a", "b/zzz"), "target", "b/zzz"),
    (_wire("a", "b/zzz/in1"), "target", "b/zzz/in1"),
])
def test_a_name_the_component_does_not_have(tools, level, wire, end, lost):
    design = _at(level, [_op("a", "noise"), _op("b")], [wire])
    path = "/project1/" + ("box" if level == 1 else "outer/box")
    place = f"{path}.connections[0].{'from' if end == 'source' else 'to'}"
    ((message, where),) = tools.errors(design)
    assert f": the {end} '{lost}' names no operator inside '" in message and where == place
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "ERROR" and f"({place})" in answer["message"]


# ---------------------------------------------------------------------------
# What builds stays valid
# ---------------------------------------------------------------------------
@LEVELS
@pytest.mark.parametrize("ops,wires", [
    ([_op("n", "noise"), _fx()], [_wire("n", "fx")]),
    ([_op("n", "noise"), _fx()], [_wire("n", "fx/in1", to_input=0)]),
    ([_op("n", "noise"), _fx(), _op("m", "composite")], [_wire("n", "m"), _wire("n", "m")]),
    ([_op("n", "noise"), _fx()], [_wire("fx/in1", "fx/sub/in1", to_input=0)]),
    ([_op("n", "noise"), _fx()], [_wire("fx/sub/out1", "fx/out1")]),
    ([_op("n", "noise"), _op("pal", "base", "COMP", palette="one")], [_wire("n", "pal/in1")] * 2),
], ids=["the only In op", "named and numbered in one wire", "one source on two inputs",
        "inside the component, numbered", "out of the inner component",
        "twice into a palette component"])
def test_a_wire_that_builds_is_valid(tools, level, ops, wires):
    """The last one: the build writes a wire into a palette component's In op once, however
    often the design gives it."""
    design = _at(level, ops, wires)
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        assert tools.build(design, mode)["status"] == "SUCCESS"


# ---------------------------------------------------------------------------
# Ticket 171: an operator's "inputs" that name an Out op or a helper DAT
# ---------------------------------------------------------------------------
_GLSL = _op("g", "glsl", pixel_shader="void main() {}")


@LEVELS
@pytest.mark.parametrize("ops", [
    [_comp("k", _op("out1", "out")), _op("t", inputs=["k/out1"])],
    [_comp("k", _op("out1", "out")), _op("t", inputs=[{"src": "k/out1", "index": 0}])],
    [_GLSL, _op("s", "select", "DAT", inputs=["g_pixel"])],
    [_GLSL, _op("s", "select", "DAT", inputs=["g_info"])],
], ids=["an Out op", "an Out op with its number", "the shader DAT", "the info DAT"])
def test_an_input_that_names_an_out_op_or_a_helper_dat(tools, level, ops):
    design = _at(level, ops)
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        assert tools.build(design, mode)["status"] == "SUCCESS"


@LEVELS
def test_a_helper_dat_in_the_list_of_connections(tools, level):
    design = _at(level, [_GLSL, _op("s", "select", "DAT")], [_wire("g_pixel", "s")])
    assert tools.errors(design) == []
    assert tools.build(design)["status"] == "SUCCESS"


@LEVELS
def test_no_wire_goes_into_a_helper_dat(tools, level):
    """It is a source and no target: the build cannot write a wire into it."""
    design = _at(level, [_GLSL, _op("txt", "text", "DAT")], [_wire("txt", "g_pixel")])
    path = ["/project1", "/project1/box", "/project1/outer/box"][level]
    place = f"{path}.connections[0].to" if level else "connections[0].to"
    ((message, where),) = tools.errors(design)
    assert ": the target 'g_pixel' names no operator " in message and where == place
    for mode in ("toe", "tox"):
        assert tools.build(design, mode)["status"] == "ERROR"


@pytest.mark.requires_kb        # the build looks "pixeldat" up there
@LEVELS
def test_a_shader_dat_under_a_name_the_design_gives(tools, level):
    """The build makes ``mine`` for the shader text, so a wire can come from it (ticket
    204). Until then both tools knew a helper by its host's name only and refused it."""
    design = _at(level, [_op("g", "glsl", pixel_shader="void main() {}",
                             parameters={"pixeldat": "mine"}),
                         _op("s", "select", "DAT", inputs=["mine"])])
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "SUCCESS", answer["message"]
        (dat,), (reader,) = ([*(tools.out_dir / mode).rglob(n)] for n in ("mine.n", "s.n"))
        assert dat.parent == reader.parent and "0\tmine" in reader.read_text(encoding="utf-8")


def test_a_helper_dat_inside_a_component_wired_from_the_list_above(tools):
    design = _at(0, [_comp("c", _GLSL, _op("s", "select", "DAT"))], [_wire("c/g_pixel", "c/s")])
    assert tools.errors(design) == []
    assert tools.build(design)["status"] == "SUCCESS"


@pytest.mark.parametrize("name", ["zzz", "g_zzz", "zzz_pixel", "n_pixel", "own_pixel", "n/zzz"])
def test_an_input_that_is_neither_is_refused_with_its_place(tools, name):
    """``n_pixel``: no DAT is docked to a Noise TOP. ``own_pixel``: that GLSL TOP names a
    DAT of the design as its shader, so the build docks none for it."""
    design = _at(0, [_GLSL, _op("n", "noise"), _op("txt", "text", "DAT"),
                     _op("own", "glsl", parameters={"pixeldat": "txt"}),
                     _op("s", "select", "DAT", inputs=[name])])
    ((message, where),) = tools.errors(design)
    assert f": the source '{name}' names no operator at the top level" in message
    assert where == "operators[4].inputs[0]"


def test_the_root_of_the_design_is_the_root_of_the_path(tools):
    design = {"meta": {"root_comp": "show"}, **_at(0, [
        _comp("k", _op("out1", "out")), _GLSL, _op("t", inputs=["k/out1"]),
        _op("s", "select", "DAT", inputs=["g_pixel"]), _op("u", inputs=["zzz"])])}
    ((message, where),) = tools.errors(design)
    assert ": the source 'zzz' names no operator at the top level" in message
    assert where == "operators[4].inputs[0]"


def test_one_wire_written_on_the_operator_and_in_the_list_is_one_wire(tools):
    """Both spellings give one path, so the wire counts once in what is validated."""
    design = _at(0, [_comp("k", _op("out1", "out")), _op("t", inputs=["k/out1"])])
    network = srv._converter.from_builder(copy.deepcopy(design))
    ((source, target),) = [(c.source, c.target) for c in network.connections]
    listed = srv._converter.from_builder(
        _at(0, [_comp("k", _op("out1", "out")), _op("t")], [_wire("k/out1", "t")]))
    assert [(c.source, c.target) for c in listed.connections] == [(source, target)]
    assert re.fullmatch(r"/project1/k/out1", source)


# ---------------------------------------------------------------------------
# A palette component: the same answer at every level (follow-up of ticket 170)
# ---------------------------------------------------------------------------
def _beside(palette, level, wires):
    return _at(level, [_op("n", "noise"), _op("m", "noise"), _op("g", "noise"), _op("k"),
                       {"name": "pal", "palette": palette}],
               [_wire(*w[:2], **({"to_input": w[2]} if len(w) > 2 else {})) for w in wires])


def _rows(tools, mode, name="pal"):
    """[(source, In op)] of the wires into a component, as the build wrote them."""
    (found,) = (tools.out_dir / mode).rglob(f"{name}.network")
    lines = found.read_text(encoding="utf-8").split("{")[1].split("}")[0].split("\n")
    return [(a.split("\t")[1], b.strip()) for a, b in zip(lines[1::3], lines[2::3])]


@LEVELS
@pytest.mark.parametrize("palette,wires,words", [
    ("one", [("n", "pal/in9")], "no in op named 'in9'"),
    ("one", [("n", "pal/zz/in1")], "no in op named 'zz/in1'"),
    ("one", [("n", "pal/zz/in1", 0)], "names In op 'zz/in1' but asks for input 0"),
    ("one", [("n", "pal"), ("m", "pal")], "wire"),
    ("one", [("n", "pal/in1"), ("m", "pal")], "wire"),
    ("pair", [("n", "pal")], "has 2 in ops: ['in1', 'in2']"),
    ("two", [("n", "pal"), ("m", "pal"), ("g", "pal")], "Cannot wire 3 bare input(s)"),
    ("blind", [("n", "pal")], "contains no in operators"),
    ("blind", [("pal", "k")], "never itself a data source"),
    ("pair", [("pal", "k")], "has 2 out ops: ['out1', 'out2']"),
    ("one", [("pal/out9", "k")], "has no out op named 'out9'"),
])
def test_a_wire_a_palette_component_does_not_take(tools, level, palette, wires, words):
    design = _beside(palette, level, wires)
    errors = tools.errors(design)
    assert len(errors) == 1 and words in errors[0][0], errors
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "ERROR" and words in answer["message"], answer["message"]
        if level:   # one rule for both tools; the top level has its own stage for td_validate
            assert errors[0][0] in answer["message"]


@pytest.mark.parametrize("wire,end", [(("n", "pal/in9"), "to"), (("pal/out9", "k"), "from")])
def test_the_refusal_names_the_wire_and_what_to_write(tools, wire, end):
    ((message, _),) = tools.errors(_beside("one", 2, [("n", "m"), wire]))
    assert f"(outer/box.connections[1].{end})" in message, message
    assert "'outer/box/pal'" in message
    ((message, _),) = tools.errors({"operators": [_comp(
        "box", {"name": "pal", "palette": "one"}, _op("k", inputs=["pal/out9"]))]})
    assert message.endswith("(box/k.inputs[0])."), message


@LEVELS
@pytest.mark.parametrize("palette,wires,rows", [
    ("one", [("n", "pal")], [("n", "in1")]),
    ("one", [("n", "pal")] * 2, [("n", "in1")]),
    ("one", [("n", "pal"), ("n", "pal/in1")], [("n", "in1")]),
    ("one", [("n", "pal/in1"), ("n", "pal")], [("n", "in1")]),
    ("one", [("n", "pal/in1")] * 2, [("n", "in1")]),
    ("two", [("n", "pal"), ("m", "pal")], [("n", "in1"), ("m", "in2")]),
    ("two", [("n", "pal"), ("m", "pal/in1")], [("m", "in1"), ("n", "in2")]),
    ("two", [("n", "pal"), ("n", "pal"), ("m", "pal")], [("n", "in1"), ("m", "in2")]),
    ("pair", [("n", "pal/in2")], [("n", "in2")]),
])
def test_a_wire_a_palette_component_takes_is_written_once(tools, level, palette, wires, rows):
    """One wire written twice is one wire, whether or not it names the In op."""
    design = _beside(palette, level, wires)
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "SUCCESS", answer["message"]
        assert _rows(tools, mode) == rows


@LEVELS
@pytest.mark.parametrize("palette,source", [("one", "pal"), ("two", "pal"), ("pair", "pal/out2")])
def test_a_wire_out_of_a_palette_component(tools, level, palette, source):
    design = _beside(palette, level, [(source, "k")])
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        assert tools.build(design, mode)["status"] == "SUCCESS"


@pytest.mark.parametrize("palette,source", [("one", "pal/out9"), ("pair", "pal"),
                                            ("blind", "pal"), ("blind", "pal/out1")])
def test_a_wire_out_of_one_is_refused_in_one_sentence_at_the_top_level_too(tools, palette, source):
    design = _beside(palette, 0, [(source, "k")])
    ((message, place),) = tools.errors(design)
    assert place == "connections[0].from"
    assert message.rstrip(".") in tools.build(design)["message"], message


ROOTS = pytest.mark.parametrize("root", ["project1/", "/project1/"])


@ROOTS
@pytest.mark.parametrize("palette,wires,rows", [
    ("one", [("*c/out1", "pal"), ("c/out1", "pal")], [("c/out1", "in1")]),
    ("one", [("*c/out1", "pal/in1"), ("c/out1", "pal/in1")], [("c/out1", "in1")]),
    ("one", [("n", "*pal"), ("*n", "pal/in1"), ("n/out1", "pal")], [("n", "in1")]),
    ("two", [("*n", "pal/in2"), ("m", "*pal/in1")], [("m", "in1"), ("n", "in2")]),
])
def test_the_root_in_front_of_a_name_makes_no_second_wire(tools, root, palette, wires, rows):
    """Ticket 205: 'project1/c/out1' and 'c/out1' are one source."""
    design = _beside(palette, 0, [[end.replace("*", root) for end in w] for w in wires])
    design["operators"].append(_fx())
    design["operators"][-1]["name"] = "c"
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "SUCCESS", answer["message"]
        assert _rows(tools, mode) == rows


@ROOTS
@pytest.mark.parametrize("palette,wire,words", [
    ("one", ("*pal/out9", "k"), "no out op named 'out9'"),
    ("blind", ("*pal", "k"), "never itself a data source"),
    ("one", ("n", "*pal/in9"), "no in op named 'in9'"),
])
def test_the_root_in_front_of_a_name_hides_nothing(tools, root, palette, wire, words):
    design = _beside(palette, 0, [[end.replace("*", root) for end in wire]])
    ((message, _),) = tools.errors(design)
    assert words in message, message
    assert message.rstrip(".") in tools.build(design)["message"]


def _in_a_parent(palette, *wires):
    """A palette component and two operators placed in p by their "parent"."""
    design = _beside(palette, 0, wires)
    for op in design["operators"]:
        op["parent"] = "p"
    design["operators"] += [_comp("p"), _op("top", "null")]
    return design


@pytest.mark.parametrize("wire", [("n", "pal"), ("p/n", "p/pal"), ("n", "p/pal/in1")])
def test_a_palette_component_in_a_parent_takes_a_wire(tools, wire):
    design = _in_a_parent("one", wire)
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        assert tools.build(design, mode)["status"] == "SUCCESS"
        assert _rows(tools, mode) == [("n", "in1")]


@pytest.mark.parametrize("source", ["pal", "p/pal", "p/pal/out1"])
def test_a_wire_from_a_palette_component_in_a_parent_names_its_out_op(tools, source):
    """Ticket 204: ``p/pal`` was written without its Out op."""
    design = _in_a_parent("one", (source, "k"))
    assert tools.errors(design) == []
    for mode in ("toe", "tox"):
        assert tools.build(design, mode)["status"] == "SUCCESS"
        (found,) = (tools.out_dir / mode).rglob("k.n")
        assert "0\tpal/out1" in found.read_text(encoding="utf-8")


@pytest.mark.parametrize("wire,words", [
    (("p/pal/out9", "k"), "has no out op named 'out9'"),
    (("n", "p/pal/in9"), "has no in op named 'in9'"),
    (("pal", "top"), "takes its source from inside component 'p'"),
    (("top", "pal"), "reaches inside component 'p'"),
])
def test_a_palette_component_in_a_parent_refuses_in_one_sentence(tools, wire, words):
    design = _in_a_parent("one", wire)
    ((message, _),) = tools.errors(design)
    assert words in message, message
    for mode in ("toe", "tox"):
        answer = tools.build(design, mode)
        assert answer["status"] == "ERROR" and message.rstrip(".") in answer["message"]


@pytest.mark.parametrize("key", ["operators", "containers"])
def test_a_wire_written_above_the_component(tools, key):
    """Both ends inside one component, the wire in the list above it."""
    box = _comp("box", _op("n", "noise"), {"name": "pal", "palette": "one"})
    design = {"operators": [], key: [box], "connections": [_wire("box/n", "box/pal/in9")]}
    ((message, _),) = tools.errors(design)
    assert "no in op named 'in9'" in message and "\"to\": \"box/pal/in1\"" in message, message
    assert message in tools.build(design)["message"]


@pytest.mark.parametrize("key", ["operators", "containers"])
@pytest.mark.parametrize("ends", [("box/n", "box/pal/in1"), ("box/n", "box/pal"),
                                  ("box/pal/out1", "box/k"), ("box/pal", "box/k"),
                                  ("n", "box/pal/in1")])
def test_the_connector_the_advice_names_is_taken_from_above(tools, key, ends):
    """td_validate said that 'box/pal/in1' does not exist, and the build wrote the wire."""
    box = _comp("box", _op("n", "noise"), {"name": "pal", "palette": "one"}, _op("k"))
    design = {"operators": [_op("n", "noise")], "connections": [_wire(*ends)]}
    design[key] = design.get(key, []) + [box]
    said, built = tools.errors(design), tools.build(design)
    assert (said == []) is (built["status"] == "SUCCESS"), (said, built)
    if ends[0] != "n":
        assert said == []


def test_a_connector_of_an_external_tox_is_left_to_the_build_from_above(tools):
    box = _comp("box", _op("n", "noise"), _op("ext", "base", "COMP", external_tox="tox/other.tox"))
    assert tools.errors({"operators": [box], "connections": [_wire("box/n", "box/ext/in1")]}) == []


def test_an_external_tox_is_left_to_the_build(tools):
    """td_validate cannot read the .tox, so it judges no wire of it, at any level."""
    ext = _op("ext", "base", "COMP", external_tox="tox/other.tox")
    for level in (0, 1):
        assert tools.errors(_at(level, [_op("n", "noise"), ext, _op("k")],
                                [_wire("n", "ext/in9"), _wire("ext/out9", "k")])) == []
